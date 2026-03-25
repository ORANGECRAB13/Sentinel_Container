FROM lmsysorg/sglang:latest

RUN pip install huggingface_hub[cli]

COPY download_model.py /app/download_model.py

ARG SGLANG_MODEL=NousResearch/Hermes-2-Pro-Llama-3-8B
ENV SGLANG_MODEL=${SGLANG_MODEL}

RUN python /app/download_model.py

ENV SGLANG_MEM_FRACTION=0.75

EXPOSE 8000

CMD python -m sglang.launch_server \
    --model-path ${SGLANG_MODEL} \
    --host 0.0.0.0 \
    --port 8000 \
    --mem-fraction-static ${SGLANG_MEM_FRACTION} \
    --enable-prefix-caching \
    --max-running-requests 32
