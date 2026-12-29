
# 🌐 UAccept – Universal Acceptance Agentic AI Chatbot

An Agentic AI-powered chatbot designed to support Universal Acceptance (UA) research, knowledge retrieval, website analysis and GitHub repository analysis.

Developed in the context of the NIXI internship in collaboration with C-DAC.

---

## 1. Project Overview

Universal Acceptance (UA) ensures that all valid domain names and email addresses can be accepted, validated, stored, processed and displayed consistently, regardless of language, script or character encoding.

Many software applications still rely on ASCII-based assumptions, which can create compatibility issues for Internationalized Domain Names (IDNs) and Email Address Internationalization (EAI).

**UAccept** aims to address this challenge through an AI-powered platform that combines:

- Agentic AI
- Retrieval-Augmented Generation (RAG)
- Natural Language Processing (NLP)
- GitHub Repository Analysis
- URL Content Analysis
- Web Search
- Vision-based Image Understanding

The application provides an integrated environment for exploring UA concepts and identifying potential Universal Acceptance implementation issues.

---

## 2. Project Objectives

- Provide an intelligent assistant for Universal Acceptance knowledge.
- Retrieve information from UA reference documents.
- Support current-information discovery through web search.
- Analyze public GitHub repositories for potential UA-related code risks.
- Examine accessible website content through URL analysis.
- Search curated GitHub repositories for relevant code and documentation.
- Describe uploaded images and technical diagrams.
- Provide actionable recommendations for developers and researchers.

---

## 3. Key Features

### 3.1 UA Knowledge Assistant
- Answers questions related to Universal Acceptance.
- Covers IDNs, EAI, DNS and multilingual Internet accessibility.
- Uses document-grounded Retrieval-Augmented Generation.

### 3.2 Document-based RAG
- Supports PDF, TXT and Markdown documents.
- Extracts and processes document content.
- Performs text chunking and embedding generation.
- Combines semantic retrieval and BM25.
- Uses Reciprocal Rank Fusion (RRF) to combine retrieval rankings.

### 3.3 GitHub Repository Analyzer
- Accepts public GitHub repository URLs.
- Retrieves repository information and selected source files.
- Uses GitHub MCP integration.
- Identifies potential UA-related implementation risks.
- Provides recommendations for human review.

### 3.4 URL Analyzer
- Accepts accessible website URLs.
- Extracts readable webpage content.
- Performs text processing and retrieval.
- Generates responses based on extracted information.

### 3.5 GitHub Knowledge RAG
- Maintains a curated repository collection.
- Extracts source code and documentation.
- Generates embeddings and retrieval indexes.
- Retrieves relevant technical information.

### 3.6 Image Understanding
- Supports image uploads.
- Uses a locally hosted vision model.
- Generates descriptions of uploaded images.
- Supports technical image and diagram interpretation.

---

## 4. System Architecture

The application follows a modular, agentic architecture.

```mermaid
flowchart TD
    A[User] --> B[Streamlit Interface]

    B --> C{Request Type}

    C --> D[UA Assistant]
    C --> E[GitHub Analyzer]
    C --> F[Image Analysis]

    D --> G[LangChain Agent]

    G --> H[UA Document RAG]
    G --> I[Web Search]
    G --> J[URL Analyzer]
    G --> K[GitHub Analyzer]
    G --> L[GitHub Knowledge RAG]

    H --> M[Hybrid Retrieval]
    L --> M

    M --> N[All-MiniLM Embeddings]
    K --> O[GitHub MCP Server]

    H --> P[Relevant Context]
    I --> P
    J --> P
    K --> P
    L --> P

    P --> Q[Llama 3.2]
    Q --> R[Generated Response]
    R --> B

    F --> S[Moondream Vision Model]
    S --> B
```

### Architecture Layers

| Layer | Components | Responsibility |
|---|---|---|
| Presentation | Streamlit | User interaction |
| Orchestration | LangChain | Agent and tool coordination |
| Knowledge | RAG, BM25, RRF | Information retrieval |
| Analysis | GitHub and URL analyzers | Technical inspection |
| Integration | Ollama API, GitHub MCP | External tool and model communication |
| AI Models | Llama, MiniLM, Moondream | Language, embeddings and vision |

---

## 5. Project Workflow

1. User submits a question, GitHub repository, website URL or image.
2. Streamlit receives and processes the input.
3. The LangChain agent selects the appropriate tool for conversational requests.
4. The selected component retrieves documents, web information, repository files or webpage content.
5. RAG performs semantic and lexical retrieval where applicable.
6. Retrieved context is supplied to the language model.
7. Ollama executes the requested local model inference.
8. The generated response is returned to the Streamlit interface.

Image analysis follows a separate workflow using the vision model.

---

## 6. Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend development |
| Streamlit | Web application interface |
| LangChain | Agent orchestration |
| Ollama | Local AI model serving |
| Llama 3.2 3B | Conversational language model |
| All-MiniLM | Text embedding generation |
| Moondream | Image understanding |
| RAG | Knowledge-grounded generation |
| BM25 | Keyword-based retrieval |
| RRF | Hybrid retrieval ranking |
| GitHub MCP Server | Repository access |
| Requests | HTTP communication |
| Git / GitHub | Version control |

---

## 7. AI Models Used

### Llama 3.2 3B
- Main conversational language model.
- Processes user queries.
- Supports agent-based response generation.
- Generates natural-language answers.

### All-MiniLM
- Converts text into numerical embeddings.
- Supports semantic similarity search.
- Used in document and repository retrieval.

### Moondream
- Vision-language model.
- Processes uploaded images.
- Generates image descriptions.

---

## 8. APIs and Integrations

### Ollama REST API

Used to communicate with locally hosted AI models.

Configured endpoint:

`http://192.168.208.1:11434`

Chat endpoint:

`POST /api/chat`

### GitHub MCP Server

Provides read-only repository access and source-file retrieval through Model Context Protocol.

### Web Search Integration

Uses the DDGS Python package to retrieve web search results.

### HTTP/HTTPS

Used to retrieve accessible webpage content for URL analysis.

---

## 9. Project Directory Structure

```text
ua_agentic_chatbot/
│
├── app.py
├── agentic_ua.py
├── github_analyzer.py
├── github_mcp_client.py
├── url_analyzer.py
│
├── github_knowledge/
│   ├── github_rag.py
│   └── repositories.json
│
├── ua_documents/
│   └── UA reference documents
│
├── .env
├── requirements.txt
└── README.md
```

---

## 10. Installation and Setup

### Prerequisites

- Python 3.10 or compatible project-supported version
- Ollama
- Git
- WSL Ubuntu (for the configured development environment)
- GitHub access for repository analysis

### Step 1: Clone the Repository

```bash
git clone https://github.com/shaliniarul1610-create/UA_Chatbot_NIXI.git

cd UA_Chatbot_NIXI
```

### Step 2: Create a Virtual Environment

```bash
python -m venv .venv_wsl

source .venv_wsl/bin/activate
```

### Step 3: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 4: Download Ollama Models

```bash
ollama pull llama3.2:3b

ollama pull all-minilm:latest

ollama pull moondream
```

### Step 5: Configure Environment Variables

Create a `.env` file in the project root.

```env
OLLAMA_URL=http://YOUR_OLLAMA_HOST:11434

CHAT_MODEL=llama3.2:3b

EMBED_MODEL=all-minilm:latest

VISION_MODEL=moondream

GITHUB_TOOLSETS=default,git

GITHUB_ANALYZER_MAX_FILES=40
```

Replace `YOUR_OLLAMA_HOST` with the reachable address of your Ollama server.

For the existing Windows-hosted Ollama and WSL setup, use the configured WSL-to-Windows host address.

### Step 6: Start the Application

```bash
python -m streamlit run app.py
```

Open the application:

http://localhost:8501

---

## 11. Testing and Validation

The following areas should be validated:

| Component | Testing |
|---|---|
| UA Assistant | Questions about IDNs, EAI and UA |
| Document RAG | Retrieval from uploaded reference documents |
| Web Search | Retrieval of relevant online information |
| GitHub Analyzer | Public repository inspection |
| URL Analyzer | Accessible webpage content extraction |
| GitHub Knowledge RAG | Retrieval from curated repositories |
| Image Analysis | Image upload and description |
| Ollama | Model availability and connectivity |

---

## 12. Limitations

- Repository analysis is bounded by file-selection and processing limits.
- Static analysis findings require manual verification.
- Dynamic website content may not be extracted successfully.
- Vision-model output may not accurately recognize all text in complex images.
- Local model performance depends on available hardware and resources.
- The application does not provide formal Universal Acceptance certification.

---


Developed as a collaborative project in the context of the NIXI internship in collaboration with C-DAC.

The foundational application includes the Streamlit interface, LangChain chatbot, local Ollama configuration, initial document-based RAG pipeline and image-description functionality.

Subsequent project enhancements include GitHub repository analysis, GitHub MCP integration, URL analysis, curated repository knowledge retrieval, functionality integration, testing and debugging.

---

## 14. Acknowledgement

We acknowledge the guidance and support of the National Internet Exchange of India (NIXI) and C-DAC in the context of this Universal Acceptance project.

The project aims to contribute to awareness, research and technical understanding of Universal Acceptance and multilingual Internet accessibility.

---

## 15. Conclusion

UAccept combines Agentic AI, Retrieval-Augmented Generation, local language models, repository analysis and image understanding in a unified application.

By connecting UA reference knowledge with practical website and source-code investigation, the project aims to assist developers and researchers in understanding potential Universal Acceptance implementation challenges.

**Project:** UAccept – Universal Acceptance Agentic AI Chatbot

**Domain:** Artificial Intelligence | Internet Governance | Universal Acceptance

**Organization:** NIXI, in collaboration with C-DAC
```

## 8. Before pushing the README to GitHub

Make sure your configuration does not expose private information. In particular, do not upload `.env`, API credentials, tokens or personal machine paths.

Run:

```bash
git status
```

Then save the README:

```bash
git add README.md
git commit -m "Add comprehensive UAccept project README"
git push origin main
```

