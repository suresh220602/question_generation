import re
import argparse
import os
from pymongo import MongoClient
from datetime import datetime


def setup_mongodb():
    """Setup MongoDB connection and get required collections"""
    client = MongoClient('mongodb://localhost:27017/')
    db = client['question_generation']
    
    # Get feature topics with their IDs
    feature_topics_collection = db['feature_topics']
    topics = []
    for topic in feature_topics_collection.find():
        topics.append({
            'id': topic['_id'],
            'topic': topic['topic']
        })
    
    # Get brand categories with their IDs
    brands_collection = db['brands']
    category_id_map = {}  
    
    for brand in brands_collection.find():
        if 'categories' in brand:
            for category in brand['categories']:
                category_id_map[category] = brand['_id']
    
    return topics, category_id_map


def debug_response_structure(response_text):
    """Debug function to understand the structure of ChatGPT's response"""
    print("\n🔍 DEBUG: Response Structure Analysis")
    print("="*50)
    
    lines = response_text.split('\n')
    
    for i, line in enumerate(lines):
        if line.strip():
            line_info = f"Line {i:2d}: "
            
            # Categorize the line
            if '?' in line:
                line_info += "[QUESTION?] "
            if re.match(r'^\d+\.', line.strip()):
                line_info += "[NUMBERED] "
            if any(word in line.lower() for word in ['queries', 'questions', 'prompts']):
                line_info += "[HEADER?] "
            if line.strip().endswith(':'):
                line_info += "[COLON] "
            if '"' in line:
                line_info += "[QUOTES] "
            if line.startswith('###') or line.startswith('#'):
                line_info += "[MARKDOWN] "
                
            line_info += line.strip()[:100]
            print(line_info)
    
    print("="*50)


def extract_all_questions_aggressively(response_text, topics):
    """AGGRESSIVE extraction - captures ALL possible questions without filtering"""
    prompts_by_topic = {}
    current_topic = None
    all_questions = []
    
    print("🎯 AGGRESSIVE EXTRACTION - Capturing ALL questions...")
    print(f"Response length: {len(response_text)} characters")
    
    # Clean the response text and split into lines
    lines = response_text.split('\n')
    
    # Create topic mapping for flexible matching
    topic_keywords = []
    for topic in topics:
        topic_keywords.append({
            'full_name': topic['topic'],
            'keywords': topic['topic'].lower().split()
        })
    
    for i, line in enumerate(lines):
        line = line.strip()
        
        # Skip empty lines
        if not line:
            continue
        
        # Look for topic headers - ANY line that might indicate a new topic
        topic_found = False
        
        # Method 1: Check for numbered topic headers
        if re.match(r'^\d+\.\s*[A-Z]', line) and not line.endswith('?'):
            for topic_info in topic_keywords:
                topic_name = topic_info['full_name']
                if any(keyword in line.lower() for keyword in topic_info['keywords']):
                    current_topic = topic_name
                    if current_topic not in prompts_by_topic:
                        prompts_by_topic[current_topic] = []
                    topic_found = True
                    print(f"✅ Found numbered topic: {current_topic}")
                    break
        
        # Method 2: Check for lines with topic keywords but no question mark
        if not topic_found and not line.endswith('?'):
            for topic_info in topic_keywords:
                topic_name = topic_info['full_name']
                keyword_matches = sum(1 for keyword in topic_info['keywords'] if keyword in line.lower())
                
                if keyword_matches >= 2 or (len(topic_info['keywords']) <= 2 and keyword_matches >= 1):
                    if len(line) < 150:  # Headers are usually shorter
                        current_topic = topic_name
                        if current_topic not in prompts_by_topic:
                            prompts_by_topic[current_topic] = []
                        topic_found = True
                        print(f"✅ Found keyword topic: {current_topic}")
                        break
        
        if topic_found:
            continue
        
        # EXTRACT ALL QUESTIONS - NO FILTERING
        if line.endswith('?') and len(line) > 10:
            question_text = None
            
            # Extract from various formats
            if '"' in line:
                # Extract from quotes
                quote_matches = re.findall(r'"([^"]*\?)"', line)
                for match in quote_matches:
                    question_text = match.strip()
                    if len(question_text) > 10:
                        break
            
            if not question_text:
                # Try numbered format
                numbered_match = re.match(r'^\d+\.\s*["\']?(.+\?)["\']?$', line)
                if numbered_match:
                    question_text = numbered_match.group(1).strip()
            
            if not question_text:
                # Try bullet format
                bullet_match = re.match(r'^[•\-\*]\s*["\']?(.+\?)["\']?$', line)
                if bullet_match:
                    question_text = bullet_match.group(1).strip()
            
            if not question_text:
                # Just take the whole line if it ends with ?
                question_text = line.strip()
            
            # Clean the question
            if question_text:
                # Remove leading/trailing quotes
                question_text = re.sub(r'^["\']|["\']$', '', question_text)
                
                # Only skip if it's clearly not a real question
                skip_phrases = ['here are', 'these are', 'following are', 'below are']
                should_skip = any(phrase in question_text.lower() for phrase in skip_phrases)
                
                if not should_skip and len(question_text) > 5:
                    # Add to current topic or create a general category
                    if not current_topic:
                        current_topic = "General Questions"
                        if current_topic not in prompts_by_topic:
                            prompts_by_topic[current_topic] = []
                    
                    prompts_by_topic[current_topic].append(question_text)
                    all_questions.append(question_text)
                    print(f"   📝 CAPTURED: {question_text[:80]}...")
    
    # Debug: Print what was captured
    print(f"\n🔍 AGGRESSIVE EXTRACTION RESULTS:")
    total_prompts = 0
    for topic, prompts in prompts_by_topic.items():
        print(f"   {topic}: {len(prompts)} questions")
        total_prompts += len(prompts)
    
    print(f"   TOTAL: {total_prompts} questions captured")
    
    return prompts_by_topic


def save_questions_to_database(prompts_by_topic, topics, category_id_map):
    """Save extracted questions to MongoDB"""
    try:
        client = MongoClient('mongodb://localhost:27017/')
        db = client['question_generation']
        response_collection = db['prompts']
        
        saved_count = 0
        all_questions = []
        
        for topic_name, prompts in prompts_by_topic.items():
            # Find the matching topic ID
            topic_id = None
            for known_topic in topics:
                if (known_topic['topic'].lower() in topic_name.lower() or 
                    topic_name.lower() in known_topic['topic'].lower()):
                    topic_id = known_topic['id']
                    break
            
            # If no exact match, try partial matching
            if not topic_id:
                for known_topic in topics:
                    if any(word in topic_name.lower() for word in known_topic['topic'].lower().split()):
                        topic_id = known_topic['id']
                        break
            
            # If still no match, use the first topic ID as fallback
            if not topic_id and topics:
                topic_id = topics[0]['id']
            
            for prompt_text in prompts:
                # Find category ID
                category_id = None
                for category_name, brand_id in category_id_map.items():
                    if any(word in prompt_text.lower() for word in category_name.lower().split()):
                        category_id = brand_id
                        break
                
                # If no category match, use the first available category ID
                if not category_id and category_id_map:
                    category_id = list(category_id_map.values())[0]
                
                # Save ALL questions - NO FILTERING
                question_doc = {
                    'question': prompt_text,
                    'feature_topic_id': topic_id,
                    'category_id': category_id,
                    'created_at': datetime.now()
                }
                
                # Save to response collection
                result = response_collection.insert_one(question_doc)
                saved_count += 1
                all_questions.append(prompt_text)
                print(f"💾 Saved (ID: {result.inserted_id}): {prompt_text[:50]}...")
        
        return saved_count, all_questions
    except Exception as e:
        print(f"❌ Database save failed: {e}")
        return 0, []


def parse_response_file(filename):
    """Parse a response file and extract questions"""
    try:
        with open(filename, 'r', encoding='utf-8') as f:
            response_text = f.read()
        
        if not response_text.strip():
            print(f"❌ File {filename} is empty")
            return False
        
        print(f"📖 Reading file: {filename}")
        print(f"📄 File size: {len(response_text)} characters")
        
        # Get MongoDB data
        topics, category_id_map = setup_mongodb()
        
        # Debug the structure
        debug_response_structure(response_text)
        
        # Extract questions aggressively
        prompts_by_topic = extract_all_questions_aggressively(response_text, topics)
        
        total_questions = sum(len(prompts) for prompts in prompts_by_topic.values())
        if total_questions == 0:
            print("❌ No questions found in the response!")
            return False
        
        # Display extracted questions
        print("\n" + "="*60)
        print("EXTRACTED QUESTIONS")
        print("="*60)
        for topic, prompts in prompts_by_topic.items():
            print(f"\nTopic: {topic}")
            print("-" * (len(topic) + 7))
            for i, prompt in enumerate(prompts, 1):
                print(f"{i}. {prompt}")
        
        # Save to database
        print("\n💾 Saving to database...")
        saved_count, all_questions = save_questions_to_database(prompts_by_topic, topics, category_id_map)
        
        print(f"\n✅ Successfully saved {saved_count} questions to database")
        return True
        
    except FileNotFoundError:
        print(f"❌ File not found: {filename}")
        return False
    except Exception as e:
        print(f"❌ Error parsing file: {e}")
        return False


def list_response_files():
    """List all available response files"""
    if not os.path.exists("responses"):
        print("❌ No responses directory found")
        return []
    
    files = [f for f in os.listdir("responses") if f.endswith('.txt')]
    files.sort(reverse=True)  # Sort by newest first
    
    if not files:
        print("❌ No response files found in responses/ directory")
        return []
    
    print("\n📁 Available response files:")
    for i, filename in enumerate(files, 1):
        filepath = os.path.join("responses", filename)
        size = os.path.getsize(filepath)
        print(f"{i}. {filename} ({size} bytes)")
    
    return files


def main():
    parser = argparse.ArgumentParser(description='Parse ChatGPT response files and save questions to database')
    parser.add_argument('--file', type=str, help='Specific file to parse')
    parser.add_argument('--latest', action='store_true', help='Parse the latest file')
    parser.add_argument('--list', action='store_true', help='List available files')
    
    args = parser.parse_args()
    
    print("🎯 ChatGPT Response Parser")
    print("="*50)
    
    if args.list:
        list_response_files()
        return
    
    filename = None
    
    if args.file:
        filename = args.file
        if not filename.startswith("responses/"):
            filename = os.path.join("responses", filename)
    elif args.latest:
        files = list_response_files()
        if files:
            filename = os.path.join("responses", files[0])
            print(f"📄 Using latest file: {filename}")
        else:
            return
    else:
        # Interactive mode
        files = list_response_files()
        if not files:
            return
        
        try:
            choice = input("\nEnter file number to parse (or 0 to exit): ").strip()
            if choice == '0':
                return
            
            file_index = int(choice) - 1
            if 0 <= file_index < len(files):
                filename = os.path.join("responses", files[file_index])
            else:
                print("❌ Invalid choice")
                return
        except ValueError:
            print("❌ Please enter a valid number")
            return
    
    if filename and os.path.exists(filename):
        success = parse_response_file(filename)
        if success:
            print("🎉 Parsing completed successfully!")
        else:
            print("❌ Parsing failed!")
    else:
        print(f"❌ File not found: {filename}")


if __name__ == "__main__":
    main()