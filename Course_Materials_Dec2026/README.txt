Building AI Applications and Intelligent Chatbots
Delegate materials, 6-8 December 2026
=================================================

What is in this folder
----------------------
Labs\         The nine course notebooks (Notebook_1 to Notebook_9) and preflight.py.
starter-kit\  The Monday kit: a small, complete chatbot service you can point at your own documents.
Slides\       The course slides as a PDF.

Before you start a lab
----------------------
1. Make sure Ollama is running (the Ollama icon is in the system tray, or run: ollama serve).
2. Open Jupyter and choose the kernel "Python (bai-icc)" for every notebook
   (Kernel menu, Change kernel). Another kernel may not have the course packages.
3. Optional readiness check, from the Labs folder:
   python preflight.py

Run the notebooks in order, from the same Labs folder. Notebook 3 creates the folder
chroma_data and Notebook 5 creates chroma_day2; Notebook 6 reads what Notebook 5 stored.

Models used
-----------
mistral (Notebooks 1 to 6), llama3.2:3b (Notebooks 7 to 9 and the starter kit),
nomic-embed-text (all embeddings). Notebook 2 also compares phi3 and llama3.1, and
Notebook 8 benchmarks qwen2.5:3b. Check what is installed with: ollama list

The starter kit
---------------
See starter-kit\README.md. In short, from the starter-kit folder:
   python -m kit.ingest      index the documents in data\docs
   python -m kit.evaluate    run the golden-set test gate
   python server.py          then open http://127.0.0.1:8080 and http://127.0.0.1:8080/dashboard

Everything runs locally. No data leaves your machine and no API keys are needed.
