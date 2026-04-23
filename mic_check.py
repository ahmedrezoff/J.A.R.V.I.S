import pyaudio

p = pyaudio.PyAudio()
print("\n--- AVAILABLE MICROPHONES ---")
for i in range(p.get_device_count()):
    info = p.get_device_info_by_index(i)
    if info['maxInputChannels'] > 0:  # Only show devices that can record
        print(f"ID [{i}]: {info['name']}")
p.terminate()
print("-----------------------------\n")