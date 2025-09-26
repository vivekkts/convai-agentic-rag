import yaml
import os
import pprint
from typing import List, Optional

# --- Pydantic and Core LangChain/LangGraph Libraries ---
from pydantic import BaseModel
from langchain.docstore.document import Document
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import StateGraph, END
import chromadb # Import the chromadb client library
from chromadb.utils import embedding_functions # Import embedding function utility

# --- Environment Setup ---
# Create a .env file in your directory with your GOOGLE_API_KEY
from dotenv import load_dotenv
load_dotenv()

# --- 1. KNOWLEDGE BASE LOADING ---

def load_and_prepare_knowledge_base(file_path: str = 'knowledge_base.yml') -> List[Document]:
    """
    Loads the Tally reports knowledge base from a YAML file, formats it,
    and converts it into a list of LangChain Document objects for RAG.

    Args:
        file_path: The path to the YAML knowledge base file.

    Returns:
        A list of Document objects ready for embedding and retrieval.
    """
    print(f"--- Loading knowledge base from '{file_path}' ---")
    try:
        with open(file_path, 'r') as file:
            kb_data = yaml.safe_load(file)
    except FileNotFoundError:
        print(f"ERROR: The file '{file_path}' was not found. Please ensure it exists.")
        return []
    except yaml.YAMLError as e:
        print(f"ERROR: Could not parse the YAML file. {e}")
        return []

    documents = []
    # The top-level key in our YAML is 'reports'
    for report in kb_data.get('reports', []):
        # Create a document for the main report
        report_content = f"Report Name: {report.get('name', 'N/A')}\nDescription: {report.get('description', 'N/A')}\nUse Cases: {report.get('use_cases', 'N/A')}"
        report_metadata = {
            "source": report.get('name', 'N/A'),
            "type": "Report"
        }
        documents.append(Document(page_content=report_content, metadata=report_metadata))

        # Create separate documents for each configuration within the report
        for config in report.get('configurations', []):
            config_content = f"Configuration for '{report.get('name', 'N/A')}' Report: {config.get('name', 'N/A')}\nDescription: {config.get('description', 'N/A')}\nUse Cases: {config.get('use_cases', 'N/A')}"
            config_metadata = {
                "source": report.get('name', 'N/A'),
                "config_name": config.get('name', 'N/A'),
                "type": "Configuration"
            }
            documents.append(Document(page_content=config_content, metadata=config_metadata))

    print(f"--- Knowledge base loaded successfully. Found {len(documents)} documents. ---")
    return documents

# --- 2. AGENT STATE DEFINITION ---

class RAGAgentState(BaseModel):
    """
    Defines the state for our RAG agent using Pydantic for compatibility.
    """
    question: str
    documents: Optional[List[Document]] = None
    generation: str = ""
    iterations: int = 0

    class Config:
        arbitrary_types_allowed = True

# --- 3. GRAPH NODES IMPLEMENTATION ---

# Initialize models and retriever globally to avoid re-initialization in each node call
try:
    # Prepare documents and retriever
    docs = load_and_prepare_knowledge_base()
    if docs:
        text_splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
            chunk_size=500, chunk_overlap=100
        )
        doc_splits = text_splitter.split_documents(docs)

        # Initialize Gemini Embeddings from LangChain
        lc_embeddings = GoogleGenerativeAIEmbeddings(model="models/embedding-001")
        
        # --- FIX APPLIED HERE: ROBUST CHROMA INITIALIZATION ---

        # 1. Create a ChromaDB client
        persistent_client = chromadb.PersistentClient(path="./chroma_db")

        # 2. Create a Chroma-compatible embedding function from the LangChain one.
        chroma_embeddings = embedding_functions.ChromaLangchainEmbeddingFunction(lc_embeddings)

        # 3. Get or create the collection, passing the native embedding function.
        # This ensures the collection is configured correctly by ChromaDB itself.
        collection = persistent_client.get_or_create_collection(
            name="tally_kb",
            embedding_function=chroma_embeddings,
            metadata={"hnsw:space": "cosine"}
        )

        # 4. Add documents directly to the native collection if they don't exist.
        ids = [f"doc_{i}" for i in range(len(doc_splits))]
        # Check which documents are already in the collection
        existing_ids = collection.get(ids=ids)['ids']
        new_docs_to_add = []
        new_metadatas_to_add = []
        new_ids_to_add = []

        for i, doc in enumerate(doc_splits):
            if ids[i] not in existing_ids:
                new_docs_to_add.append(doc.page_content)
                new_metadatas_to_add.append(doc.metadata)
                new_ids_to_add.append(ids[i])

        if new_ids_to_add:
            print(f"--- Adding {len(new_ids_to_add)} new documents to ChromaDB. ---")
            collection.add(
                documents=new_docs_to_add,
                metadatas=new_metadatas_to_add,
                ids=new_ids_to_add
            )
        else:
            print("--- All documents already present in ChromaDB. ---")

        # 5. Initialize the LangChain Chroma vector store wrapper to use for retrieval.
        vectorstore = Chroma(
            client=persistent_client,
            collection_name="tally_kb",
            embedding_function=lc_embeddings, # The wrapper still needs the LC embedding function
        )

        print("--- ChromaDB collection configured and LangChain wrapper initialized. ---")

        retriever = vectorstore.as_retriever(search_kwargs={"k": 3})
    else:
        retriever = None

    # Initialize Gemini LLM for generation
    llm = ChatGoogleGenerativeAI(model="gemini-2.0-flash-lite", temperature=0)

except Exception as e:
    print(f"Failed to initialize models or retriever: {e}")
    retriever = None
    llm = None


def retrieve_docs(state: RAGAgentState):
    """
    Retrieves relevant documents from the vector store based on the user's question.
    """
    print("---NODE: RETRIEVE DOCUMENTS---")
    if not retriever:
        print("Retriever not available.")
        return {"documents": None, "iterations": state.iterations + 1}

    question = state.question
    documents = retriever.invoke(question)
    print(f"Retrieved {len(documents)} documents.")
    return {"documents": documents, "iterations": state.iterations + 1}

def generate_answer(state: RAGAgentState):
    """
    Generates a conversational answer using the retrieved documents and the question.
    """
    print("---NODE: GENERATE ANSWER---")
    question = state.question
    documents = state.documents

    prompt_template = """
    You are a TallyPrime expert assistant. Answer the user's question based ONLY on the following context provided.
    If the context does not contain the answer, state that you don't have enough information.
    Be friendly, concise, and clear in your response.

    CONTEXT:
    {context}

    QUESTION:
    {question}

    YOUR ANSWER:
    """
    prompt = ChatPromptTemplate.from_template(prompt_template)

    rag_chain = prompt | llm

    # Format the context from the retrieved documents
    context_str = "\n\n---\n\n".join([doc.page_content for doc in documents])

    generation = rag_chain.invoke({"context": context_str, "question": question})
    return {"generation": generation.content}

def decide_to_generate(state: RAGAgentState):
    """
    A conditional edge that decides whether to proceed with generation
    or to end if no relevant documents were found.
    """
    print("---NODE: DECIDE TO GENERATE---")
    if state.documents:
        print("Decision: Documents found. Proceeding to generate answer.")
        return "generate"
    else:
        print("Decision: No documents found. Ending.")
        return "end"

# --- 4. GRAPH ASSEMBLY ---

workflow = StateGraph(RAGAgentState)

# Define the nodes
workflow.add_node("retrieve", retrieve_docs)
workflow.add_node("generate", generate_answer)

# Define the edges and control flow
workflow.set_entry_point("retrieve")

workflow.add_conditional_edges(
    "retrieve",
    decide_to_generate,
    {
        "generate": "generate",
        "end": END,
    },
)
workflow.add_edge("generate", END)

# Compile the graph into a runnable app
app = workflow.compile()

# --- 5. RUN THE AGENT ---

if retriever and llm:
    print("\n--- TallyPrime RAG Agent is Ready ---")
    # Example 1: A question that should match a specific report
    query = input("Add a Query:")
    inputs1 = {"question": query}
    result1 = app.invoke(inputs1)
    print("\n--- Query 1 ---")
    pprint.pprint(result1)

    # # Example 2: A question about a specific configuration
    # inputs2 = {"question": "How can I see the profitability for each of my stock items?"}
    # result2 = app.invoke(inputs2)
    # print("\n--- Query 2 ---")
    # pprint.pprint(result2)

    # # Example 3: A question where no context should be found
    # inputs3 = {"question": "How do I file my income tax return?"}
    # result3 = app.invoke(inputs3)
    # print("\n--- Query 3 ---")
    # pprint.pprint(result3)
else:
    print("\n--- Agent could not be started due to initialization errors. ---")
