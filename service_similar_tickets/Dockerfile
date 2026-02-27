FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .

# Copy model files from chatbot directory
COPY ../chatbot/embeddings_train.npy .
COPY ../chatbot/texts_train.pkl .
COPY ../chatbot/row_ids_train.pkl .
COPY ../chatbot/ticket_ids_train.pkl .

# Use functions-framework for Cloud Functions v2
CMD exec functions-framework --target=main --port=$PORT
