import streamlit as st
import os
import glob
from typing import List, Optional

# --- Pydantic and Core LangChain/LangGraph Libraries ---
from pydantic import BaseModel
from langchain.docstore.document import Document
from langchain_community.document_loaders import TextLoader, PDFPlumberLoader
from langchain_community.vectorstores import FAISS
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import StateGraph, END

from utils import load_markdown_prompt

# --- Environment Setup ---
# The user should set their GOOGLE_API_KEY in Streamlit's secrets management
# For local development, a .env file is still a good option.
from dotenv import load_dotenv
load_dotenv()

# --- App Configuration & Title ---
st.set_page_config(page_title="TallyPrime RAG Agent", page_icon="📊")
st.title("Tally Chat Agent")
st.write("Ask me anything about your TallyPrime data. I can analyze data from Bills, Balance Sheets, Cash Flow, and more.")

# --- Caching for expensive operations ---
@st.cache_resource
def initialize_vector_store():
    """
    Loads documents, creates embeddings, and initializes the FAISS vector store.
    This function is cached to avoid re-running on every interaction.
    """
    REPORTS_DIR = "./rag-reports"
    if not os.path.exists(REPORTS_DIR):
        st.error(f"The reports directory '{REPORTS_DIR}' was not found. Please create it and add your .txt report files.")
        return None

    report_files = glob.glob(os.path.join(REPORTS_DIR, "*.txt"))
    if not report_files:
        st.warning(f"No .txt files found in '{REPORTS_DIR}'. The agent will not have any data to answer questions.")
        return None

    all_docs = []
    for file_path in report_files:
        try:
            loader = TextLoader(file_path=file_path, encoding="utf-8")
            docs = loader.load()
            all_docs.extend(docs)
        except Exception as e:
            st.error(f"Error loading {os.path.basename(file_path)}: {e}")
    
    if not all_docs:
        st.error("Failed to load any documents. The agent cannot proceed.")
        return None

    try:
        lc_gemini_embeddings = GoogleGenerativeAIEmbeddings(model="models/embedding-001")
        vectorstore = FAISS.from_documents(all_docs, lc_gemini_embeddings)
        return vectorstore.as_retriever(search_kwargs={"k": 10}) # Retrieve more rows for better context
    except Exception as e:
        st.error(f"Failed to initialize FAISS Vector Store: {e}")
        return None

@st.cache_resource
def create_rag_graph():
    """
    Creates and compiles the LangGraph agent.
    This is cached to avoid rebuilding the graph on each run.
    """
    # --- Agent State Definition ---
    class RAGAgentState(BaseModel):
        question: str
        documents: Optional[List[Document]] = None
        generation: str = ""
        class Config: arbitrary_types_allowed = True

    # --- Graph Nodes Implementation ---
    llm = ChatGoogleGenerativeAI(model="gemini-2.5-pro", temperature=0.4, streaming=True)
    retriever = st.session_state.retriever

    def retrieve_docs(state: RAGAgentState):
        
        documents = retriever.invoke(state.question)
        return {"documents": documents}

    def generate_answer(state: RAGAgentState):
        prompt_template = load_markdown_prompt("./prompt.md", context="{context}", user_query="{question}")

        prompt = ChatPromptTemplate.from_template(prompt_template)
        rag_chain = prompt | llm

        context_str = "\n".join([f"From report '{doc.metadata.get('source', 'N/A')}':\n{doc.page_content}" for doc in state.documents])

        # The stream method returns an iterator that we can pass to Streamlit
        return {"generation": rag_chain.stream({"context": context_str, "question": state.question})}

    def decide_to_generate(state: RAGAgentState):
        return "generate" if state.documents else "end"

    # --- Graph Assembly ---
    workflow = StateGraph(RAGAgentState)
    workflow.add_node("retrieve", retrieve_docs)
    workflow.add_node("generate", generate_answer)
    workflow.set_entry_point("retrieve")
    workflow.add_conditional_edges("retrieve", decide_to_generate, {"generate": "generate", "end": END})
    workflow.add_edge("generate", END)
    
    return workflow.compile()

# --- Main Application Logic ---

# Initialize retriever and graph in session state
if "retriever" not in st.session_state:
    st.session_state.retriever = initialize_vector_store()

if "graph" not in st.session_state:
    if st.session_state.retriever:
        st.session_state.graph = create_rag_graph()
    else:
        st.session_state.graph = None

# Initialize chat history
if "messages" not in st.session_state:
    st.session_state.messages = []

# Display chat messages from history on app rerun
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# Accept user input
if prompt := st.chat_input("What would you like to know?"):
    if not st.session_state.graph:
        st.error("The RAG agent is not initialized. Please check your report files and API key.")
    else:
        # Add user message to chat history
        st.session_state.messages.append({"role": "user", "content": prompt})
        # Display user message in chat message container
        with st.chat_message("user"):
            st.markdown(prompt)

        # Display assistant response in chat message container
        with st.chat_message("assistant"):
            response_placeholder = st.empty()
            full_response = ""
            
            # Stream the response from the graph
            inputs = {"question": prompt}
            # Correctly process the stream from the graph
            for chunk in st.session_state.graph.stream(inputs, {"recursion_limit": 100}):
                # Check if the 'generate' node's output is in the chunk
                if generation_chunk := chunk.get("generate"):
                    if generation := generation_chunk.get("generation"):
                        # The generation is a streaming iterator itself
                        for part in generation:
                            full_response += part.content
                            response_placeholder.markdown(full_response + "▌")
            
            response_placeholder.markdown(full_response)
        
        # Add assistant response to chat history
        st.session_state.messages.append({"role": "assistant", "content": full_response})