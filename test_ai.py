import os
from dotenv import load_dotenv
import replicate

load_dotenv()

token = os.getenv("REPLICATE_API_TOKEN")

print("Replicate token loaded:", bool(token))

output = replicate.run(
    "meta/meta-llama-3-8b-instruct",
    input={
        "prompt": "Say hello and tell me you are ready to be my AI meeting assistant."
    }
)

print("AI response:")
print(output)