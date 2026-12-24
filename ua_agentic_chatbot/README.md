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


## Multi-repository GitHub Knowledge RAG (new)

The project now includes a separate GitHub knowledge-retrieval agent that indexes a curated catalog of up to 25 public repositories. It is distinct from `analyze_github_repository`:

- **GitHub Knowledge RAG** searches across the locally indexed repository collection for general questions and implementation examples.
- **GitHub Repository Analyzer** remains available for a user-supplied repository URL and performs a limited static UA-indicator scan.

### Build the GitHub knowledge index

1. Start Ollama and make sure the configured embedding model is available:
   ```powershell
   ollama pull all-minilm:latest
   ```
2. Start the app:
   ```powershell
   streamlit run app.py
   ```
3. In the Streamlit sidebar, click **Build / refresh GitHub knowledge index**.
4. Wait for the indexing report. Unavailable repositories, API errors, or repositories without supported text files are reported and skipped.
5. Ask questions in the normal chat interface. For example:
   - How does IDNA handle internationalized domain names?
   - What is SMTPUTF8 and where is it implemented?
   - Which Unicode normalization or validation approaches appear in the indexed projects?
   - Compare the UA guidance in the local documents with implementation examples from GitHub.

The catalog is `github_knowledge/repositories.json`. It contains 23 candidate public repositories across Unicode, IDN/IDNA, EAI/email validation, URL handling, web frameworks and Internet infrastructure. The indexer checks each repository live; the configured count is not a guarantee that every repository will be accessible or successfully indexed.

### Optional GitHub API token

Public repositories can be fetched without authentication, but unauthenticated GitHub API rate limits are lower. To raise the limit, create a GitHub personal access token with read-only public repository access and set it in the environment before starting Streamlit:

```powershell
$env:GITHUB_TOKEN="YOUR_TOKEN"
streamlit run app.py
```

Do not commit the token or put it in source files. A token is optional; never use a token with broader permissions than required.

### Index behavior and limitations

- Repository content and embeddings are stored locally in `github_knowledge/index.json`; this generated file is excluded from Git.
- The indexer prioritizes README, documentation and relevant source files, and applies per-repository file/chunk limits to keep local indexing manageable.
- Rebuild the index to refresh it. It is not a live search of GitHub on every chat question.
- Retrieval combines Ollama semantic embeddings with BM25 keyword ranking and reciprocal-rank fusion.
- Answers should cite the returned repository and file URLs. The model can still make mistakes; verify important implementation details against the linked source.
- Only public repository content is fetched. This is a research aid, not a formal UA compliance certification.
