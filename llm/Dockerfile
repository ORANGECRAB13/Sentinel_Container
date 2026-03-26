FROM lmsysorg/sglang:v0.4.1-cu124

RUN pip install huggingface_hub[cli]

COPY download_model.py /app/download_model.py

ENV SGLANG_MODEL=Qwen/Qwen2.5-0.5B-Instruct
ENV SGLANG_MEM_FRACTION=0.50
# Model weights are mounted at runtime via volume — not baked into image.
# Run scripts/download_model.sh on the host once before starting the stack.
ENV HF_HOME=/models

EXPOSE 8000

CMD python3 -m sglang.launch_server \
    --model-path ${SGLANG_MODEL} \
    --host 0.0.0.0 \
    --port 8000 \
    --mem-fraction-static ${SGLANG_MEM_FRACTION} \
    --max-running-requests 32
