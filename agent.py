import asyncio
import logging
from livekit.agents import Agent, AgentSession, JobContext, WorkerOptions, cli, llm
from livekit.plugins import deepgram, groq, cartesia, silero
from dotenv import load_dotenv
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Medical terminology dictionary for CT reports
CT_MEDICAL_TERMS = [
    "attenuation", "enhancement", "lesion", "nodule", "mass",
    "consolidation", "opacification", "pneumothorax", "effusion",
    "mediastinum", "parenchyma", "bronchiectasis", "emphysema",
    "lymphadenopathy", "cardiomegaly", "pleural", "pulmonary",
    "anterior", "posterior", "superior", "inferior", "lateral",
    "contralateral", "ipsilateral", "heterogeneous", "homogeneous",
    "calcification", "necrosis", "edema", "hemorrhage", "ischemia"
]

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
                                model="nova-3-medical",  # Medical-specific model
                                language="en-US",
                                smart_format=True,
                            ),
                            llm=groq.LLM(model="llama-3.3-70b-versatile"),
                            tts=cartesia.TTS(voice="79a125e8-cd45-4c13-8a67-188112f4dd22"),
                        )
    
    # Start the session
    await session.start(agent=agent, room=ctx.room)
    
    # Greet the user
    await session.generate_reply(
        instructions="Greet the doctor professionally and tell them to say 'start dictation' when ready."
    )
    
    logger.info("🎤 CT Report Agent is ready!")
    
    # Monitor for transcriptions
    @session.on("user_speech_committed")
    def on_user_speech(transcription: str,):
        global report_text, is_dictating, current_section
        
        user_text = transcription.lower().strip()
        logger.info(f"👤 User said: {transcription}")
        
        # Check for commands
        if "start report" in user_text or "begin report" in user_text:
            is_dictating = True
            logger.info("✅ Dictation STARTED")
            asyncio.create_task(
                session.generate_reply(instructions="Say 'Dictation started' briefly")
            )
            
        elif "stop dictation" in user_text or "pause" in user_text:
            is_dictating = False
            logger.info("⏸️  Dictation STOPPED")
            asyncio.create_task(
                session.generate_reply(instructions="Say 'Dictation stopped' briefly")
            )
            
        elif "new section" in user_text:
            section = user_text.replace("new section", "").strip()
            current_section = section.upper()
            report_text.append(f"\n\n{current_section}:")
            logger.info(f"📋 New section: {current_section}")
            asyncio.create_task(
                session.generate_reply(instructions=f"Say 'Recording {current_section}' briefly")
            )
            
        elif "delete last sentence" in user_text and report_text:
            if report_text:
                deleted = report_text.pop()
                logger.info(f"🗑️  Deleted: {deleted}")
                asyncio.create_task(
                    session.generate_reply(instructions="Say 'Deleted' briefly")
                )
            
        elif "read back" in user_text:
            current_report = "\n".join(report_text)
            logger.info(f"📖 Current Report:\n{current_report}")
            asyncio.create_task(
                session.generate_reply(instructions=f"Read this report aloud: {current_report}")
            )
            
        elif "finalize report" in user_text or "complete report" in user_text:
            final_report = "\n".join(report_text)
            logger.info(f"✅ FINAL REPORT:\n{final_report}")
            report_text.append("\n\n[REPORT FINALIZED]")
            asyncio.create_task(
                session.generate_reply(instructions="Say 'Report finalized' briefly")
            )
            
        elif is_dictating and not any(cmd in user_text for cmd in ["repeat", "say"]):
            # This is actual dictation content - use original casing
            report_text.append(transcription)
            logger.info(f"📝 Recorded: {transcription}")
    
    # Add this after creating the assistant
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
        
    # Keep the agent running
    await asyncio.sleep(float('inf'))


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))