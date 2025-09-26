import os

def load_markdown_prompt(file_path: str, context: str = "", user_query: str = "") -> str:
    """
    Loads a prompt from a specified markdown or text file and dynamically appends context and a user query.

    Args:
        file_path: The full path to the .md or .txt file.
        context: Optional string containing the context (e.g., retrieved RAG documents).
        user_query: Optional string for the user's specific question.

    Returns:
        The content of the file as a string, with context and query appended if provided.
        Returns an error message string if the file is not found.
    """
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            prompt_content = f.read()
        
        # Dynamically append context if it's provided
        if context:
            prompt_content += f"\n\n CONTEXT: {context}"

        # Dynamically append the user query if it's provided
        if user_query:
            prompt_content += f"\n\n USER QUERY: {user_query}"

        prompt_content += "\n\n YOUR ANSWER:"

        return prompt_content
        
    except FileNotFoundError:
        print(f"Error: The file was not found at the path: {file_path}")
        return "Error: Prompt file not found."
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        return f"An unexpected error occurred: {e}"
