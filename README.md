#  UA Agentic Chatbot

### An AI-Powered Multi-Agent System for Universal Acceptance (UA) Compliance and Analysis

##  Overview

The **UA Agentic Chatbot** is an AI-powered, multi-agent application designed to improve awareness, understanding, and implementation of **Universal Acceptance (UA)** across websites, applications, and digital platforms.

Universal Acceptance ensures that all valid domain names and email addresses, including those containing non-Latin scripts, new domain extensions, and internationalized characters, are accepted, validated, stored, processed, and displayed correctly by Internet-enabled applications.

This project uses an agentic AI architecture to analyze user queries, GitHub repositories, URLs, and UA-related knowledge sources to provide relevant insights and recommendations.

##  Objectives

- Promote Universal Acceptance awareness and implementation.
- Identify potential UA compliance issues in source code.
- Analyze GitHub repositories for UA-related compatibility concerns.
- Examine websites and URLs for potential UA issues.
- Provide contextual answers using Retrieval-Augmented Generation (RAG).
- Recommend improvements to make applications more UA-ready.

##  Key Features

### 1. UA Knowledge Assistant
- Answers questions related to Universal Acceptance.
- Provides information about IDNs, EAI, DNS, and multilingual Internet accessibility.
- Uses a knowledge-based retrieval approach to generate contextual responses.

### 2. GitHub Repository Analyzer
- Analyzes public GitHub repositories.
- Retrieves and examines relevant source files.
- Identifies potential Universal Acceptance compatibility issues.
- Provides suggestions for improving UA compliance.

### 3. URL Analyzer
- Accepts website URLs for analysis.
- Extracts relevant website content.
- Examines potential UA-related compatibility concerns.
- Provides recommendations for improvement.

### 4. RAG-Based Knowledge Retrieval
- Retrieves relevant information from available knowledge sources.
- Uses document-based retrieval to improve answer relevance.
- Combines retrieved context with an LLM to generate responses.

### 5. Agent Orchestration
- Routes user queries to the appropriate agent.
- Coordinates the UA Knowledge Assistant, GitHub Analyzer, and URL Analyzer.
- Provides a unified chatbot interface.

##  System Architecture

The application follows a multi-agent architecture:

```text
                 User
                   |
                   v
             Streamlit UI
                   |
                   v
          Agent Orchestrator
                   |
        +----------+----------+
        |          |          |
        v          v          v
    UA Knowledge  GitHub    URL
      Agent       Analyzer  Analyzer
        |          |          |
        v          v          v
     RAG / Docs  GitHub API  Web Extraction
        |          |          |
        +----------+----------+
                   |
                   v
             LLM (Ollama)
                   |
                   v
          Contextual Response
                   |
                   v
                User
```

## 🛠️ Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python |
| Frontend | Streamlit |
| Agent Framework | LangChain |
| LLM Integration | Ollama |
| Language Model | Configurable Ollama model |
| Knowledge Retrieval | RAG |
| Repository Analysis | GitHub MCP |
| Web Extraction | BeautifulSoup |
| Document Processing | PyPDF |
| Search | DuckDuckGo Search |
| Environment Management | Python Virtual Environment |

## 📂 Project Structure

```text
ua_agentic_chatbot/
│
├── app.py
├── agentic_ua.py
├── github_analyzer.py
├── github_mcp_client.py
├── url_analyzer.py
│
├── data/
├── faq_db/
├── processed/
├── test_upload/
│
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

## ⚙️ Installation and Setup

### Prerequisites

- Python 3.12 or compatible version
- Git
- Ollama
- GitHub account
- Internet connection

### 1. Clone the Repository

```bash
git clone https://github.com/shaliniarul1610-create/UA_Chatbot.git

cd UA_Chatbot
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

Activate the environment:

**Windows:**
```powershell
.venv\Scripts\activate
```

**Linux / WSL:**
```bash
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
python -m pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create a `.env` file using `.env.example` as a reference.

Configure the required credentials and settings, including GitHub authentication if required.

Do not commit API keys, access tokens, or other sensitive credentials.

### 5. Configure Ollama

Install Ollama and download your preferred supported language model.

Example:

```bash
ollama pull llama3.2:1b
```

Start Ollama:

```bash
ollama serve
```

### 6. Run the Application

```bash
streamlit run app.py
```

Open the local URL displayed in your terminal to access the chatbot.

##  Testing

The following scenarios can be used to test the application:

| Module | Test Scenario |
|---|---|
| UA Knowledge Assistant | Ask questions about IDNs, EAI, and Universal Acceptance. |
| GitHub Analyzer | Provide a public GitHub repository URL for analysis. |
| URL Analyzer | Submit a website URL for inspection. |
| Agent Orchestration | Submit different queries and verify that the appropriate agent is selected. |
| RAG | Ask questions related to uploaded or indexed UA documents. |

##  Universal Acceptance Areas Covered

- **Internationalized Domain Names (IDNs):** Domain names represented in different scripts and languages.
- **Email Address Internationalization (EAI):** Support for internationalized email addresses.
- **Domain Name System (DNS):** The infrastructure supporting domain name resolution.
- **Multilingual Internet:** Enabling users to access the Internet in their preferred languages and scripts.
- **UA Compliance:** Ensuring applications correctly handle all valid domain names and email addresses.

##  Future Enhancements

- Automated UA compliance scoring.
- More detailed code-level recommendations.
- Support for additional programming languages and frameworks.
- Integration with UA test suites and validation tools.
- Enhanced multilingual query support.
- Detailed reports with identified issues and suggested fixes.
- Improved agent coordination and response optimization.

##  Collaboration

Contributions and suggestions are welcome!

1. Fork the repository.
2. Create a feature branch.
3. Implement your changes.
4. Submit a Pull Request.
5. Describe your changes and testing results.

##  Project Development

Developed as part of an **Internet Governance Internship at the National Internet Exchange of India (NIXI)**, with a focus on Universal Acceptance and multilingual Internet accessibility.

##  References

- [Universal Acceptance Steering Group (UASG)](https://uasg.tech/)
- [ICANN](https://www.icann.org/)
- [Internet Corporation for Assigned Names and Numbers – UA Resources](https://www.icann.org/resources/pages/universal-acceptance-2018-12-14-en)
- [Ollama](https://ollama.com/)
- [LangChain](https://www.langchain.com/)

