# flask_server.py
from flask import Flask, jsonify, render_template
from livekit import api
import os
from flask_cors import CORS
from dotenv import load_dotenv
load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY')
CORS(app)

@app.route('/api/token')
def get_token():
    room_name = f"ct-report-{os.urandom(4).hex()}"
    
    token = api.AccessToken(
        os.getenv('LIVEKIT_API_KEY'),
        os.getenv('LIVEKIT_API_SECRET')
    ).with_identity("doctor") \
     .with_grants(api.VideoGrants(
         room_join=True,
         room=room_name,
         can_publish=True,
         can_subscribe=True,
     )).to_jwt()
    
    return jsonify({
        'url': os.getenv('LIVEKIT_URL'),
        'token': token
    })

@app.route('/')
def home():
    return render_template('web2.html')

if __name__ == '__main__':
    app.run(port=5000)