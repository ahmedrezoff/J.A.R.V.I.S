import pyaudio
import numpy as np

# Change this number to test different mics
DEVICE_ID = 5  

p = pyaudio.PyAudio()

try:
    stream = p.open(format=pyaudio.paInt16, channels=1, rate=16000, 
                    input=True, frames_per_buffer=4096, input_device_index=DEVICE_ID)
    print(f"\n[+] Successfully opened Mic ID {DEVICE_ID}.")
    print("Speak out loud! Press Ctrl+C to stop.\n")
    
    while True:
        data = stream.read(4096, exception_on_overflow=False)
        audio_data = np.frombuffer(data, dtype=np.int16)
        peak = np.max(np.abs(audio_data))
        
        # Draw a visual volume bar
        bars = "█" * int(peak / 200)
        print(f"Vol: {peak:05d} | {bars}")

except Exception as e:
    print(f"[-] ERROR with Mic ID {DEVICE_ID}: {e}")
finally:
    p.terminate()