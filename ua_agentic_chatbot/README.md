# Universal Acceptance Agentic Chatbot

A local Streamlit chatbot with:
- LangChain tool-using Router Agent
- RAG over local UA PDF/TXT/Markdown documents
- Hybrid retrieval: Ollama embeddings + BM25 + Reciprocal Rank Fusion
- Web search via DuckDuckGo
- URL Analyzer for basic URL/IDN and UA-readiness signals
- GitHub Repository Analyzer for limited static scans of public repositories
- Image description via a local Ollama vision model

## 1. Requirements
- Windows 10/11
- Python 3.10 or newer
- Ollama installed and running
- Internet connection for package installation and web search

## 2. PowerShell setup

```powershell
cd path\to\ua_agentic_chatbot
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation, use:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## 3. Download Ollama models

In a separate PowerShell terminal:
```powershell
ollama pull llama3.2:1b
ollama pull all-minilm
ollama pull moondream
ollama serve
```
If Ollama is already running in the background, you do not need to start `ollama serve` again.

`moondream` is only for image descriptions. It may still be slow on low-memory hardware. The chatbot text model and embedding model are separate.

## 4. Add UA documents
Copy your official UA reference PDFs into `ua_documents`.
Supported formats: PDF, TXT and Markdown.

## 5. Run
```powershell
streamlit run app.py
```
Open the local URL shown by Streamlit, normally http://localhost:8501.

## 6. Build the document index
In the app sidebar, click **Build / refresh document index**. This extracts document text, splits it into chunks, creates embeddings through Ollama, and saves `ua_index.json`.

Run this again whenever you add or change reference documents.

## How routing works
The LangChain agent receives the question and chooses:
- `search_ua_documents` for local UA reference material
- `web_search` for current information
- both tools for comparisons or questions needing both sources

Image uploads are sent to the separate Ollama vision model.

## Troubleshooting
- Ollama connection error: ensure Ollama is running and `http://127.0.0.1:11434` responds.
- Model not found: run the relevant `ollama pull` command.
- Empty knowledge base: add PDFs to `ua_documents` and rebuild the index.
- Tool routing is imperfect with small models: if the 1B model does not reliably select tools, use a stronger tool-calling model supported by Ollama, such as `qwen2.5:3b` if your PC can run it. Tool-calling quality depends on the model.
- Image description needs a vision model; `llama3.2:1b` is text-only.
- Web search requires internet access.

## Important
This is a starter implementation for local development, not a production-secure deployment. Review web results and citations, add file-size/type validation, authentication and stronger error handling before public deployment.


## New analyzer modules
- `url_analyzer.py`: exposes the `analyze_url` LangChain tool.
- `github_analyzer.py`: exposes the `analyze_github_repository` LangChain tool.
- `agentic_ua.py`: registers both tools with the existing UA knowledge and web-search tools. The orchestrator can invoke multiple tools for one user request.

The GitHub analyzer currently uses the public GitHub REST API and does not require a personal access token for public repositories. API rate limits may apply. Do not commit personal access tokens or `.env` secrets to Git.
