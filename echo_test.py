import speech_recognition as sr
import os

print("\n--- ECHO TEST INITIALIZING ---")
r = sr.Recognizer()

# We are testing ID 17. 
try:
    with sr.Microphone(device_index=1) as source:
        print("\n[!] Recording... SAY SOMETHING LOUDLY RIGHT NOW!")
        audio = r.listen(source, timeout=5, phrase_time_limit=3)
        
        print("[+] Got it! Saving and playing back...")
        with open("test.wav", "wb") as f:
            f.write(audio.get_wav_data())
            
        # This will open Windows Media Player to play the file
        os.system("start test.wav")

except Exception as e:
    print(f"\n[-] ERROR: {e}")