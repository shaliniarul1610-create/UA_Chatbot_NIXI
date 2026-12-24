import streamlit as st
from pathlib import Path
from agentic_ua import answer_question, describe_image, ingest_documents, check_ollama
from github_knowledge.github_rag import build_github_knowledge_index, get_github_index_status

BASE = Path(__file__).parent
DOCS = BASE / "ua_documents"

st.set_page_config(page_title="UA Agentic Chatbot", page_icon="🌐", layout="wide")
st.title("🌐 Universal Acceptance – Agentic AI Chatbot")
st.caption("UA Knowledge RAG • Multi-Repository GitHub RAG • URL Analyzer • GitHub Analyzer • Web Search • Image Analysis")

with st.sidebar:
    st.header("System status")
    if st.button("Check Ollama connection"):
        ok, msg = check_ollama()
        st.success(msg) if ok else st.error(msg)
    st.divider()
    st.subheader("Knowledge base")
    st.write(f"PDF/TXT/MD files: {len(list(DOCS.glob('*')))}")
    if st.button("Build / refresh document index", use_container_width=True):
        with st.spinner("Reading documents and generating embeddings..."):
            try:
                count = ingest_documents()
                st.success(f"Indexed {count} text chunks.")
            except Exception as e:
                st.error(str(e))
    st.caption("Add UA reference PDFs to the ua_documents folder, then rebuild the index.")
    st.divider()
    st.subheader("GitHub knowledge base")
    gh_status = get_github_index_status()
    if gh_status["ready"]:
        st.success(
            f"GitHub index ready: {gh_status['repositories']} repositories, "
            f"{gh_status['chunks']} searchable chunks."
        )
    else:
        st.info("GitHub repository collection has not been indexed yet.")
    if st.button("Build / refresh GitHub knowledge index", use_container_width=True):
        status_area = st.empty()
        with st.spinner("Fetching repositories and creating local embeddings..."):
            try:
                summary = build_github_knowledge_index(progress=lambda msg: status_area.caption(msg))
                st.success(
                    f"Indexed {summary['indexed_repository_count']} repositories "
                    f"and {summary['chunk_count']} chunks."
                )
                with st.expander("Repository indexing report"):
                    for report in summary["repository_reports"]:
                        st.write(
                            f"{report['repository']} — {report['status']} "
                            f"({report.get('chunks_indexed', 0)} chunks)"
                        )
            except Exception as e:
                st.error(str(e))
    st.caption(
        "Indexes up to 25 curated public repositories. Build once, then ask questions "
        "across the collection. Refresh when you want updated repository content."
    )
    st.divider()
    st.subheader("Model settings")
    st.code("Chat: llama3.2:1b\nEmbeddings: all-minilm\nVision: moondream")
    st.caption("Models can be changed in agentic_ua.py.")

if "messages" not in st.session_state:
    st.session_state.messages = []

for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

tab_chat, tab_image = st.tabs(["Ask the UA assistant", "Describe an image"])

with tab_chat:
    question = st.chat_input("Ask about Universal Acceptance, EAI, IDNs, UA readiness...")
    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Router agent is selecting the best source..."):
                try:
                    result = answer_question(question)
                    st.markdown(result)
                    st.session_state.messages.append({"role": "assistant", "content": result})
                except Exception as e:
                    st.error(str(e))

with tab_image:
    uploaded = st.file_uploader("Upload an image to describe", type=["png", "jpg", "jpeg", "webp"])
    prompt = st.text_input("Optional instruction", "Describe this image and explain any visible UA-related content.")
    if uploaded and st.button("Describe image", type="primary"):
        with st.spinner("Vision model is analysing the image..."):
            try:
                result = describe_image(uploaded.getvalue(), prompt)
                st.markdown(result)
            except Exception as e:
                st.error(str(e))
