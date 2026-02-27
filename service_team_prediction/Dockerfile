FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .

# Copy model file from chatbot directory
COPY ../chatbot/predict_team_model.pkl .

# Use functions-framework for Cloud Functions v2
CMD exec functions-framework --target=team_prediction --port=$PORT
