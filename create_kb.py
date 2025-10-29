import os
import yaml

def create_knowledge_base_from_reports(reports_dir='rag-reports', output_file='knowledge_base.yml'):
    """
    Generates a knowledge base YAML file from text files in a directory.
    """
    kb_data = {'reports': []}
    if not os.path.exists(reports_dir):
        print(f"Error: Directory '{reports_dir}' not found.")
        return

    for filename in os.listdir(reports_dir):
        if filename.endswith('.txt'):
            report_name = os.path.splitext(filename)[0]
            file_path = os.path.join(reports_dir, filename)
            try:
                with open(file_path, 'r') as f:
                    content = f.read()
                
                report_entry = {
                    'name': report_name,
                    'description': f'This document contains the {report_name} report.',
                    'use_cases': f'Used for understanding {report_name}.',
                    'content': content 
                }
                kb_data['reports'].append(report_entry)
            except Exception as e:
                print(f"Error reading {file_path}: {e}")

    if kb_data['reports']:
        try:
            with open(output_file, 'w') as f:
                yaml.dump(kb_data, f, default_flow_style=False)
            print(f"Knowledge base created at '{output_file}'")
        except Exception as e:
            print(f"Error writing to {output_file}: {e}")

if __name__ == '__main__':
    create_knowledge_base_from_reports()