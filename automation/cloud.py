"""Run modal deploy cloud.py from this folder. Only server code is included."""
from pathlib import Path
import json
import re
import modal

root = Path(__file__).resolve().parent
app = modal.App("churchcaption-qwen", include_source=False)
cache = modal.Volume.from_name("churchcaption-hf", create_if_missing=True)
reference_file = root/"pc_environment.json"
reference = json.loads(reference_file.read_text(encoding="utf-8")) if reference_file.exists() else {}
revision = reference.get("cached_model_revision") or ""
if revision and not re.fullmatch(r"[0-9a-f]{40}",revision):
    raise ValueError("Invalid PC model commit")
# Match text/audio processing dependencies when the PC fingerprint is available.
# Keep the vLLM/torch CUDA wheel pairing chosen for the cloud GPU; never install
# a Blackwell-specific runtime blindly into the existing working cloud image.
pins=[]
for package in ("transformers","tokenizers","numpy","librosa","qwen-omni-utils",
                "soundfile","soxr","accelerate"):
    v=reference.get("packages",{}).get(package)
    if v and re.fullmatch(r"[0-9A-Za-z.!+_-]+", v):
        pins.append(f"{package}=={v}")
# serialized=True requires the same Python major/minor as the GitHub runner.
# The PC reference uses Python 3.12; librosa 1.0.1 requires Python >=3.12.
image = (modal.Image.debian_slim(python_version="3.12")
    .apt_install("libgomp1", "libsndfile1", "sox", "ffmpeg", "build-essential")
    .pip_install("qwen-asr[vllm]==0.0.6", "vllm==0.14.0", "torch==2.9.1",
                 "fastapi", "uvicorn[standard]", *pins)
    .env({"HF_HOME":"/models/hf", "VLLM_WORKER_MULTIPROC_METHOD":"spawn",
          "HF_HUB_DISABLE_TELEMETRY":"1", "VLLM_NO_USAGE_STATS":"1",
          "ASR_MODEL_REVISION":revision, "CC_DEPLOY_TARGET":"modal"})
    .add_local_file(root/"server"/"server.py", "/root/cc_server.py")
    .add_local_file(root/"server"/"version.json", "/root/version.json"))

@app.function(image=image, gpu=["L4","A10"], cpu=4, memory=16384, serialized=True,
              min_containers=0, max_containers=1, scaledown_window=60,
              timeout=10800, volumes={"/models":cache})
@modal.concurrent(max_inputs=4)
@modal.asgi_app(requires_proxy_auth=True)
def captions():
    print("ChurchCaption: GPU container started", flush=True)
    import cc_server
    model = cc_server.load_model()
    print("ChurchCaption: Qwen model loaded", flush=True)
    return cc_server.create_app(model)
