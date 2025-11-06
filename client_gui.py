"""
CT Report GUI Client - User Interface
Run this AFTER the agent worker is running

Requirements:
pip install PySide6 livekit livekit-api

Environment Variables:
export LIVEKIT_URL="wss://your-project.livekit.cloud"
export LIVEKIT_API_KEY="your-api-key"
export LIVEKIT_API_SECRET="your-api-secret"

Usage:
1. Start the agent worker first: python ct_agent_worker.py start
2. Then run this GUI: python ct_gui_client.py
3. Click START to connect and speak
"""

import sys
import os
import asyncio
from dotenv import load_dotenv
import uuid
from threading import Thread
from datetime import datetime
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QTextEdit, QLabel, QFrame, QStatusBar, QMessageBox
)
from PySide6.QtCore import Qt, Signal, QObject
from PySide6.QtGui import QFont, QTextCursor
import pyaudio

from livekit import rtc, api

load_dotenv()

# Get credentials from environment
LIVEKIT_URL = os.getenv("LIVEKIT_URL")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET")


class ClientSignals(QObject):
    """Signals for GUI updates"""
    status_update = Signal(str)
    log_message = Signal(str)
    error_occurred = Signal(str)


class LiveKitClient:
    """LiveKit client that publishes microphone audio"""
    
    def __init__(self, signals: ClientSignals):
        self.signals = signals
        self.room = None
        self.running = True
        
    async def connect_and_publish(self, room_url: str, token: str):
        """Connect to room and publish microphone"""
        try:
            self.room = rtc.Room()
            
            # Event handlers
            @self.room.on("participant_connected")
            def on_participant_connected(participant: rtc.RemoteParticipant):
                self.signals.log_message.emit(
                    f"✅ Agent joined: {participant.identity}"
                )
            
            @self.room.on("track_subscribed")
            def on_track_subscribed(
                track: rtc.Track,
                publication: rtc.TrackPublication,
                participant: rtc.RemoteParticipant,
            ):
                if track.kind == rtc.TrackKind.KIND_AUDIO:
                    self.signals.log_message.emit("🔊 Receiving agent audio")
                    audio_stream = rtc.AudioStream(track)
                    asyncio.create_task(self._play_audio_stream(audio_stream))
            
            # Connect to room
            self.signals.status_update.emit("🔄 Connecting to room...")
            await self.room.connect(room_url, token)
            self.signals.status_update.emit("🟢 Connected!")
            self.signals.log_message.emit(f"📡 Room: {self.room.name}")
            
            # Get local microphone track
            self.signals.log_message.emit("🎤 Accessing microphone...")
            
            # Create audio source
            audio_source = rtc.AudioSource(sample_rate=48000, num_channels=1)
            local_mic = rtc.LocalAudioTrack.create_audio_track("microphone", audio_source)
            
            # Start capturing from microphone
            asyncio.create_task(self._capture_microphone(audio_source))
            
            # Publish microphone
            options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
            await self.room.local_participant.publish_track(local_mic, options)
            
            self.signals.status_update.emit("🎤 Microphone active - Speak now!")
            self.signals.log_message.emit("🎤 Microphone published - Say 'Start report'")
            
            # Keep connection alive
            while self.running:
                await asyncio.sleep(0.1)
            
            # Cleanup
            await self.room.disconnect()
            self.signals.status_update.emit("⚪ Disconnected")
            
        except Exception as e:
            self.signals.error_occurred.emit(str(e))
    
    async def _capture_microphone(self, audio_source: rtc.AudioSource):
        """Capture audio from microphone and feed to audio source"""
        try:
            
            p = pyaudio.PyAudio()
            stream = p.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=48000,
                input=True,
                frames_per_buffer=480,
            )
            
            while self.running:
                data = stream.read(480, exception_on_overflow=False)
                frame = rtc.AudioFrame(
                    data=data,
                    sample_rate=48000,
                    num_channels=1,
                    samples_per_channel=480,
                )
                await audio_source.capture_frame(frame)
            
            stream.stop_stream()
            stream.close()
            p.terminate()
            
        except Exception as e:
            self.signals.error_occurred.emit(f"Microphone capture error: {e}")
    
    async def _play_audio_stream(self, audio_stream: rtc.AudioStream):
        """Play audio from agent (TTS responses)"""
        try:
            # Initialize PyAudio for playback
            p = pyaudio.PyAudio()
            playback_stream = p.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=48000,
                output=True,
                frames_per_buffer=480,
            )
            
            self.signals.log_message.emit("🔊 Audio playback started")
            
            async for audio_frame_event in audio_stream:
                frame = audio_frame_event.frame
                # Convert frame to bytes and play
                playback_stream.write(frame.data.tobytes())
            
            playback_stream.stop_stream()
            playback_stream.close()
            p.terminate()
            
        except Exception as e:
            self.signals.error_occurred.emit(f"Audio playback error: {e}")
    
    def stop(self):
        """Stop the client"""
        self.running = False

class CTReportGUI(QMainWindow):
    """Main GUI window"""
    
    def __init__(self):
        super().__init__()
        self.client = None
        self.client_thread = None
        self.client_running = False
        
        self.signals = ClientSignals()
        self.signals.status_update.connect(self.update_status)
        self.signals.log_message.connect(self.add_log)
        self.signals.error_occurred.connect(self.show_error)
        
        self.init_ui()
        self.check_credentials()
    
    def check_credentials(self):
        """Check if credentials are set"""
        if not all([LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET]):
            missing = []
            if not LIVEKIT_URL:
                missing.append("LIVEKIT_URL")
            if not LIVEKIT_API_KEY:
                missing.append("LIVEKIT_API_KEY")
            if not LIVEKIT_API_SECRET:
                missing.append("LIVEKIT_API_SECRET")
            
            QMessageBox.warning(
                self,
                "Configuration Required",
                f"Missing environment variables:\n\n{', '.join(missing)}\n\n"
                "Please set these before running."
            )
            self.start_btn.setEnabled(False)
        else:
            self.status_bar.showMessage("✅ Ready - Make sure agent worker is running!")
    
    def init_ui(self):
        """Initialize UI"""
        self.setWindowTitle("CT Report Client")
        self.setGeometry(100, 100, 800, 600)
        
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setSpacing(15)
        main_layout.setContentsMargins(20, 20, 20, 20)
        
        # Header
        header = QLabel("🏥 CT Report Dictation Client")
        header.setFont(QFont("Arial", 20, QFont.Bold))
        header.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(header)
        
        # Important notice
        notice = QLabel(
            "⚠️ Make sure the agent worker is running first!\n"
            "Run: python ct_agent_worker.py start"
        )
        notice.setAlignment(Qt.AlignCenter)
        notice.setFont(QFont("Arial", 10))
        notice.setStyleSheet("""
            background-color: #fff3cd;
            color: #856404;
            padding: 15px;
            border-radius: 8px;
            border: 2px solid #ffc107;
        """)
        main_layout.addWidget(notice)
        
        # Control buttons
        button_layout = QHBoxLayout()
        
        self.start_btn = QPushButton("🎤 START & CONNECT")
        self.start_btn.setMinimumHeight(70)
        self.start_btn.setFont(QFont("Arial", 16, QFont.Bold))
        self.start_btn.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                border-radius: 10px;
                padding: 20px;
            }
            QPushButton:hover { background-color: #45a049; }
            QPushButton:disabled { background-color: #cccccc; color: #666; }
        """)
        self.start_btn.clicked.connect(self.start_client)
        
        self.stop_btn = QPushButton("⏹️ STOP & DISCONNECT")
        self.stop_btn.setMinimumHeight(70)
        self.stop_btn.setFont(QFont("Arial", 16, QFont.Bold))
        self.stop_btn.setEnabled(False)
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #f44336;
                color: white;
                border-radius: 10px;
                padding: 20px;
            }
            QPushButton:hover { background-color: #da190b; }
            QPushButton:disabled { background-color: #cccccc; color: #666; }
        """)
        self.stop_btn.clicked.connect(self.stop_client)
        
        button_layout.addWidget(self.start_btn)
        button_layout.addWidget(self.stop_btn)
        main_layout.addLayout(button_layout)
        
        # Status
        self.status_label = QLabel("⚪ Status: Ready")
        self.status_label.setFont(QFont("Arial", 12, QFont.Bold))
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setStyleSheet("""
            padding: 15px; 
            background-color: #11224E; 
            border-radius: 8px;
            border: 2px solid #ddd;
        """)
        main_layout.addWidget(self.status_label)
        
        # Separator
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        main_layout.addWidget(line)
        
        # Voice commands
        commands_label = QLabel("""
        <b style="font-size: 13px;">📝 Voice Commands (say these after connecting):</b><br>
        <span style="font-size: 11px;">
        • <b>"Start dictation"</b> - Begin recording<br>
        • <b>"Stop dictation"</b> - Pause recording<br>
        • <b>"New section [name]"</b> - Start new section<br>
        • <b>"Delete last sentence"</b> - Remove last entry<br>
        • <b>"Finalize report"</b> - Complete report
        </span>
        """)
        commands_label.setWordWrap(True)
        commands_label.setStyleSheet("""
            background-color: #11224E; 
            padding: 15px; 
            border-radius: 8px;
            border-left: 4px solid #2196F3;
        """)
        main_layout.addWidget(commands_label)
        
        # Activity log
        log_label = QLabel("📋 Activity Log:")
        log_label.setFont(QFont("Arial", 12, QFont.Bold))
        main_layout.addWidget(log_label)
        
        self.activity_log = QTextEdit()
        self.activity_log.setFont(QFont("Consolas", 9))
        self.activity_log.setReadOnly(True)
        self.activity_log.setStyleSheet("""
            background-color: #11224E;
            border: 1px solid #ddd;
            border-radius: 5px;
            padding: 10px;
        """)
        main_layout.addWidget(self.activity_log)
        
        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Checking configuration...")
    
    def generate_token(self, room_name: str) -> str:
        """Generate token for joining room"""
        token = api.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET) \
            .with_identity("doctor") \
            .with_name("Doctor") \
            .with_grants(api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
            )) \
            .to_jwt()
        return token
    
    def start_client(self):
        """Start the client and connect"""
        if self.client_running:
            return
        
        try:
            # Generate room name
            room_name = f"ct-report-{uuid.uuid4().hex[:8]}"
            
            # Generate token
            self.add_log(f"📡 Generating token for room: {room_name}")
            token = self.generate_token(room_name)
            
            self.client_running = True
            self.start_btn.setEnabled(False)
            self.stop_btn.setEnabled(True)
            
            # Start client
            self.client = LiveKitClient(self.signals)
            self.client_thread = Thread(
                target=lambda: asyncio.run(
                    self.client.connect_and_publish(LIVEKIT_URL, token)
                ),
                daemon=True
            )
            self.client_thread.start()
            
        except Exception as e:
            self.show_error(f"Failed to start: {e}")
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
    
    def stop_client(self):
        """Stop the client"""
        if self.client:
            self.client.stop()
        
        self.client_running = False
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.add_log("⏹️ Disconnected")
    
    def update_status(self, status: str):
        """Update status"""
        self.status_label.setText(status)
        self.status_bar.showMessage(status)
    
    def add_log(self, message: str):
        """Add to activity log"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.activity_log.append(f"[{timestamp}] {message}")
        cursor = self.activity_log.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.activity_log.setTextCursor(cursor)
    
    def show_error(self, error: str):
        """Show error"""
        self.status_bar.showMessage(f"❌ {error}")
        self.add_log(f"❌ Error: {error}")
    
    def closeEvent(self, event):
        """Handle window close"""
        if self.client:
            self.client.stop()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    
    window = CTReportGUI()
    window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()