from livekit.agents import Agent, AgentSession, JobContext, WorkerOptions, cli, llm,  ConversationItemAddedEvent
from livekit.plugins import deepgram, groq, cartesia, silero
from livekit import rtc
import asyncio
import logging
import json
from dotenv import load_dotenv
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Track report state globally
report_text = []
is_dictating = False
current_section = None


async def entrypoint(ctx: JobContext):
    """Main entrypoint for the CT Report Agent"""
    
    global report_text, is_dictating, current_section
    
    logger.info(f"🏥 Starting CT Report Agent for room: {ctx.room.name}")
    
    # Connect to the room
    await ctx.connect()
    
    # Helper function to send data to web client
    async def send_to_client(data):
        try:
            payload = json.dumps(data).encode()
            logger.info(f"📤 Sending to client: {data}")
            await ctx.room.local_participant.publish_data(
                payload=payload,
                reliable=True
            )
            logger.info(f"✅ Data sent successfully")
        except Exception as e:
            logger.error(f"❌ Error sending data: {e}")
    
    # Create the agent with medical instructions
    agent = Agent(
        instructions="""You are an expert medical transcription assistant specializing in CT radiology reports.

Your responsibilities:
1. Listen for voice commands and respond appropriately
2. When dictation is active, acknowledge you're recording
3. Confirm actions briefly and professionally
4. Never add content the doctor didn't say
5. Use proper medical terminology

Commands you respond to:
- "Start dictation" or "Begin report" → Say "Dictation started" and activate recording
- "Stop dictation" or "Pause" → Say "Dictation stopped" and pause recording
- "New section [name]" → Say "Recording [section name]" and start new section
- "Delete last sentence" → Say "Deleted" and remove last entry
- "Read back" → Read the current report aloud
- "Finalize report" → Say "Report finalized" and complete the report

Keep all responses brief (1-2 sentences max). Be professional and efficient."""
    )
    
    # Create the session with medical-grade STT
    session = AgentSession(
        vad=silero.VAD.load(),
        stt=deepgram.STT(
            model="nova-3-medical",
            language="en-US",
            smart_format=True,
        ),
        llm=groq.LLM(model="llama-3.3-70b-versatile"),
        tts=cartesia.TTS(voice="79a125e8-cd45-4c13-8a67-188112f4dd22"),
    )
    
    @session.on("conversation_item_added")
    def on_conversation_item_added(event: ConversationItemAddedEvent):
        # We only want to handle user input here, not the agent's replies
        if event.item.role == "user":
            # logger.info(f"🔔 User speech committed: {event.item.text_content}")
            # Pass the text content to your handle_speech function
            # The text_content property is a string, matching your handle_speech logic
            handle_speech(event.item.text_content)
   
    
    def handle_speech(data):
        """Handle speech data regardless of format"""
        global report_text, is_dictating, current_section
        
        # Extract text from different possible formats
        if isinstance(data, str):
            transcription = data
        elif isinstance(data, llm.ChatMessage):
            if isinstance(data.content, str):
                transcription = data.content
            elif isinstance(data.content, list):
                transcription = " ".join([
                    item.text if hasattr(item, 'text') else str(item) 
                    for item in data.content
                ])
            else:
                transcription = str(data.content)
        else:
            transcription = str(data)
        
        user_text = transcription.lower().strip()
        logger.info(f"👤 User said: {transcription}")
        
        # Send transcription to web
        asyncio.create_task(send_to_client({
            "type": "transcription",
            "text": transcription
        }))

        # Check for commands
        if "start dictation" in user_text or "begin report" in user_text:
            is_dictating = True
            logger.info("✅ Dictation STARTED")

            asyncio.create_task(send_to_client({
                "type": "status",
                "message": "Dictation started",
                "isDictating": True
            }))

            asyncio.create_task(
                session.generate_reply(instructions="Say 'Started' in one word")
            )
            
        elif "stop dictation" in user_text or "pause" in user_text:
            is_dictating = False
            logger.info("⏸️  Dictation STOPPED")

            asyncio.create_task(send_to_client({
                "type": "status",
                "message": "Dictation stopped",
                "isDictating": False
            }))

            asyncio.create_task(
                session.generate_reply(instructions="Say 'Stopped' in one word")
            )
            
        elif "new section" in user_text:
            section = user_text.replace("new section", "").strip()
            current_section = section.upper()
            report_text.append(f"\n\n{current_section}:")
            logger.info(f"📋 New section: {current_section}")

            asyncio.create_task(send_to_client({
                "type": "new_section",
                "section": current_section
            }))

            asyncio.create_task(
                session.generate_reply(instructions=f"Say '{section}' only")
            )
            
        elif "delete last sentence" in user_text and report_text:
            if report_text:
                deleted = report_text.pop()
                logger.info(f"🗑️  Deleted: {deleted}")
                asyncio.create_task(send_to_client({"type": "delete_last"}))
                asyncio.create_task(
                    session.generate_reply(instructions="Say 'Deleted' only")
                )
            
        elif "read back" in user_text:
            current_report = "\n".join(report_text)
            logger.info(f"📖 Current Report:\n{current_report}")
            asyncio.create_task(
                session.generate_reply(instructions=f"Read this report aloud: {current_report}")
            )
            
        elif "finalize report" in user_text or "complete report" in user_text:
            final_report = "\n".join(report_text)
            asyncio.create_task(send_to_client({
                "type": "finalize",
                "report": final_report
            }))
            logger.info(f"✅ FINAL REPORT:\n{final_report}")
            asyncio.create_task(
                session.generate_reply(instructions="Say 'Finalized' only")
            )
            
        elif is_dictating:
            # This is actual dictation content
            report_text.append(transcription)
            asyncio.create_task(send_to_client({
                "type": "dictation",
                "text": transcription
            }))
            logger.info(f"📝 Recorded: {transcription}")
    
    # Agent speech handler
    @session.on("agent_speech_committed")
    def on_agent_speech(msg: llm.ChatMessage):
        if isinstance(msg.content, str):
            content = msg.content
        elif isinstance(msg.content, list):
            content = " ".join([
                item.text for item in msg.content 
                if hasattr(item, 'text')
            ])
        else:
            content = str(msg.content)
        
        logger.info(f"🤖 Agent said: {content}")
    
    # Start the session
    await session.start(agent=agent, room=ctx.room)
    
    # List all available events
    # logger.info(f"📋 Available session events: {dir(session._event_emitter)}")
    
    # Greet the user
    await session.generate_reply(
        instructions="Say 'Ready for dictation' in 3 words"
    )
    
    logger.info("🎤 CT Report Agent is ready!")
    
    # Keep the agent running
    await asyncio.sleep(float('inf'))


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
