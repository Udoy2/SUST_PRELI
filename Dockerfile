# Use lightweight official Python image
FROM python:3.11-slim

# Set the working directory inside the container
WORKDIR /app

# Copy requirements first to leverage Docker cache
COPY requirements.txt .

# Install dependencies without caching to keep image size small
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code
COPY main.py .

# Expose the port FastAPI runs on
EXPOSE 8000

# Run the app (0.0.0.0 is required to be accessible outside the container)
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]