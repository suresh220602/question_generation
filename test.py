import time
import random
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException
import pyperclip
from pymongo import MongoClient
from datetime import datetime
import json
import re
from pyvirtualdisplay import Display




def setup_mongodb_question_generation():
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
    categories = []
    category_id_map = {}  
    
    for brand in brands_collection.find():
        if 'categories' in brand:
            for category in brand['categories']:
                categories.append(category)
                category_id_map[category] = brand['_id']
    
    # Remove duplicates from categories list
    categories = list(set(categories))
    
    return topics, categories, category_id_map





def create_undetected_browser():
    options = uc.ChromeOptions()
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    
    options.add_experimental_option("prefs", {
        "profile.default_content_setting_values.notifications": 2,
        "profile.default_content_settings.popups": 0,
        "profile.managed_default_content_settings.images": 2,
        "profile.default_content_setting_values.clipboard": 1,
    })
    
    browser = uc.Chrome(options=options)
    browser.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    
    return browser






def generate_question_prompt(topics, categories):
    categories_str = ", ".join(categories)
    topics_list = [topic['topic'] for topic in topics]
    topics_str = ", ".join(topics_list)
    
    prompt = f"""
    for a product Generate 5 prompts each in following topics - {topics_str}. The product comes under a category of {categories_str}. make the prompts such that it should provide relevant responses related to similar brands in that category. make the prompts sound like it is provided by some naive user."""
    
    return prompt



def human_like_typing(element, text):
    for char in text:
        element.send_keys(char)
        time.sleep(random.uniform(0.05, 0.18))



def handle_all_popups(browser, wait):
    try:
        print("🔍 Checking for popups...")
        
        # Handle clipboard permission popup
        clipboard_selectors = [
            '//button[contains(text(), "Allow")]',
            '//button[text()="Allow"]',
        ]
        
        for selector in clipboard_selectors:
            try:
                elements = browser.find_elements(By.XPATH, selector)
                for element in elements:
                    if element.is_displayed() and element.is_enabled():
                        print("✅ Found 'Allow' button, clicking...")
                        browser.execute_script("arguments[0].click();", element)
                        print("✅ Clicked Allow button")
                        time.sleep(2)
                        return True
            except:
                continue
        
        # Handle other popups
        popup_selectors = [
            '//button[contains(text(), "Close")]',
            '//button[contains(text(), "Skip")]',
            '//button[contains(text(), "Not now")]',
            '//button[contains(@class, "close")]',
        ]
        
        for selector in popup_selectors:
            try:
                elements = browser.find_elements(By.XPATH, selector)
                for element in elements:
                    if element.is_displayed() and element.is_enabled():
                        browser.execute_script("arguments[0].click();", element)
                        print(f"✅ Closed popup: {element.text[:20]}...")
                        time.sleep(1)
                        return True
            except:
                continue
                
        return False
    except Exception as e:
        print(f"ℹ️ Error handling popups: {e}")
        return False




def wait_for_textarea(browser, wait):
    try:
        element = wait.until(EC.element_to_be_clickable((By.ID, "prompt-textarea")))
        print("✅ Textarea found and clickable")
        return element
    except TimeoutException:
        print("❌ Textarea not found within timeout")
        return None



def safe_click_element(browser, element):
    try:
        browser.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        time.sleep(0.5)
        browser.execute_script("arguments[0].click();", element)
        return True
    except:
        return False



def wait_for_chatgpt_response(browser, wait, timeout=120):
    start_time = time.time()
    last_text = ""
    stable_count = 0
    
    print("⏳ Waiting for ChatGPT response...")
    
    while time.time() - start_time < timeout:
        try:
            # Get response text
            selectors = [
                "div[class*='markdown']",
                "div[class*='prose']",
                "div[data-testid*='conversation']"
            ]
            
            response_text = ""
            for selector in selectors:
                try:
                    elements = browser.find_elements(By.CSS_SELECTOR, selector)
                    if elements:
                        latest = elements[-1]
                        current_text = latest.text.strip()
                        if current_text:
                            response_text = current_text
                            break
                except:
                    continue
            
            if response_text:
                if response_text == last_text:
                    stable_count += 1
                    if stable_count >= 2:
                        print("🎯 Response complete!")
                        return response_text
                else:
                    stable_count = 0
                    last_text = response_text
                    print(f"📄 Response updating... {len(response_text)} chars")
            
            time.sleep(3)
        except Exception as e:
            print(f"⚠️ Error checking response: {e}")
            time.sleep(2)
    
    print("⏰ Timeout reached")
    return last_text if last_text else "No response received"




def copy_response_text(browser):
    try:
        # Try to find and click the copy button
        copy_buttons = browser.find_elements(By.CSS_SELECTOR, 'button[class*="copy"]')
        for button in copy_buttons:
            if button.is_displayed():
                browser.execute_script("arguments[0].click();", button)
                print("✅ Copied response text using copy button")
                time.sleep(1)
                return pyperclip.paste()
    except Exception as e:
        print(f"❌ Failed to copy using button: {e}")
    
    return None




def parse_generated_questions(response_text, topics):
    prompts_by_topic = {}
    current_topic = None
    
    print("🔍 Starting to parse response...")
    print(f"Response length: {len(response_text)} characters")
    
    # Clean the response text and split into lines
    lines = response_text.split('\n')
    
    # Create a list of topic names for matching
    topic_names = [topic['topic'].lower() for topic in topics]
    
    for i, line in enumerate(lines):
        line = line.strip()
        
        # Skip empty lines and introductory text
        if not line or line.startswith("Here are") or "prompts for each" in line.lower():
            continue
            
        # Look for topic headers - these are NOT the questions!
        topic_found = False
        for topic_name in topic_names:
            if topic_name in line.lower() and len(line) < 100:  # Topic headers are usually short
                current_topic = next(topic['topic'] for topic in topics if topic['topic'].lower() == topic_name)
                if current_topic not in prompts_by_topic:
                    prompts_by_topic[current_topic] = []
                topic_found = True
                print(f"✅ Found topic header: {current_topic}")
                break
        
        # If no exact topic match found, try pattern matching for topic headers
        if not topic_found and current_topic is None:
            if (re.search(r'\d+\.\s*[A-Z][a-z]+', line) or  # Pattern like "1. Brand Awareness"
                re.search(r'^[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+Queries?$', line) or
                (any(keyword in line.lower() for keyword in ['queries', 'questions']) and len(line) < 100)):
                
                # This might be a topic header, skip it as we're looking for actual questions
                print(f"📌 Found potential topic header: {line}")
                continue
        
        # Look for ACTUAL questions - numbered items with quotes or questions marks
        if line and current_topic and len(line) > 30:  # Questions are usually longer
            # Match lines starting with numbers followed by dot and optional quotes
            match = re.match(r'^(\d+)\.\s*["]?(.+)["]?$', line)
            if match:
                prompt_text = match.group(2).strip()
                
                # Remove trailing quotes if present
                if prompt_text.startswith('"') and prompt_text.endswith('"'):
                    prompt_text = prompt_text[1:-1]
                
                # Ensure it's an actual question (not a topic header)
                if (prompt_text and len(prompt_text) > 30 and 
                    prompt_text.endswith('?') and  # Real questions usually end with ?
                    not any(topic_name in prompt_text.lower() for topic_name in topic_names)):
                    
                    prompts_by_topic[current_topic].append(prompt_text)
                    print(f"   📝 Added REAL question {match.group(1)}: {prompt_text[:60]}...")
            
            # Also check for lines that look like questions (end with ?) and are longer
            elif line.endswith('?') and len(line) > 40:
                # Clean the line (remove any leading numbers/bullets)
                clean_line = re.sub(r'^\d+\.\s*', '', line)
                clean_line = re.sub(r'^[•\-]\s*', '', clean_line)
                
                # Remove quotes if present
                if clean_line.startswith('"') and clean_line.endswith('"'):
                    clean_line = clean_line[1:-1]
                
                if (clean_line and len(clean_line) > 40 and 
                    not any(topic_name in clean_line.lower() for topic_name in topic_names)):
                    
                    prompts_by_topic[current_topic].append(clean_line)
                    print(f"   ❓ Added question: {clean_line[:60]}...")
    
    # Debug: Print what was parsed
    print(f"\n🔍 PARSING RESULTS:")
    total_prompts = 0
    for topic, prompts in prompts_by_topic.items():
        print(f"   {topic}: {len(prompts)} prompts")
        total_prompts += len(prompts)
        for i, prompt in enumerate(prompts, 1):
            print(f"      {i}. {prompt[:80]}...")
    
    print(f"   TOTAL: {total_prompts} REAL questions across {len(prompts_by_topic)} topics")
    
    return prompts_by_topic



def alternative_parse_by_sections(response_text, topics):
    prompts_by_topic = {}
    
    # Split by topic sections using various delimiters
    sections = re.split(r'\n\s*\d+\.\s+[A-Z][a-z].*Queries?\s*\n', response_text)
    
    if len(sections) > 1:
        print("🔍 Using section-based parsing...")
        
        # The first section might be introduction, process the rest
        for i, section in enumerate(sections[1:], 1):
            # Find the topic name from the section delimiter
            topic_match = re.search(r'\d+\.\s+([A-Z][a-z].*Queries?)', response_text)
            if topic_match:
                topic_name = topic_match.group(1)
                
                # Match with our known topics
                current_topic = None
                for topic in topics:
                    if topic['topic'].lower() in topic_name.lower():
                        current_topic = topic['topic']
                        break
                
                if not current_topic:
                    current_topic = topic_name
                
                if current_topic not in prompts_by_topic:
                    prompts_by_topic[current_topic] = []
                
                # Extract questions from this section
                lines = section.split('\n')
                for line in lines:
                    line = line.strip()
                    # Look for numbered questions within the section
                    match = re.match(r'^\d+\.\s*["]?(.+[?])["]?$', line)
                    if match and len(match.group(1)) > 30:
                        question = match.group(1)
                        if question.startswith('"') and question.endswith('"'):
                            question = question[1:-1]
                        prompts_by_topic[current_topic].append(question)
                        print(f"   📝 Section parsing added: {question[:60]}...")
    
    return prompts_by_topic




def save_questions_to_response_collection(prompts_by_topic, topics, category_id_map):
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
                
                # Create document for response collection - ONLY if it's a real question
                if len(prompt_text) > 30 and prompt_text.endswith('?'):
                    question_doc = {
                        'question': prompt_text,
                        'feature_topic_id': topic_id,
                        'category_id': category_id,
                    }
                    
                    # Save to response collection
                    result = response_collection.insert_one(question_doc)
                    saved_count += 1
                    all_questions.append(prompt_text)
                    print(f"💾 Saved to prompts (ID: {result.inserted_id}): {prompt_text[:50]}...")
                else:
                    print(f"⚠️  Skipping non-question: {prompt_text[:50]}...")
        
        return saved_count, all_questions
    except Exception as e:
        print(f"❌ Database save failed: {e}")
        return 0, []




def generate_questions_with_chatgpt():
    print("🚀 Starting question generation...")
    
    # Get data for question generation with IDs
    topics, categories, category_id_map = setup_mongodb_question_generation()
    
    if not topics or not categories:
        print("❌ No topics or categories found")
        return False
    
    print(f"📝 Topics: {len(topics)}")
    print(f"🏷️ Categories: {len(categories)}")
    
    # Generate prompt
    question_prompt = generate_question_prompt(topics, categories)
    print(f"📋 Prompt length: {len(question_prompt)} characters")
    
    # Setup browser
    browser = create_undetected_browser()
    wait = WebDriverWait(browser, 30)
    
    try:
        print("🌐 Navigating to ChatGPT...")
        browser.get("https://chat.openai.com/")
        time.sleep(10)
        
        # Handle popups
        handle_all_popups(browser, wait)
        
        # Find textarea
        textarea = wait_for_textarea(browser, wait)
        if not textarea:
            print("❌ Could not find textarea")
            return False
        
        # Type the question generation prompt
        print("⌨️ Typing question generation prompt...")
        human_like_typing(textarea, question_prompt)
        time.sleep(2)
        
        # Send the message
        send_btn = browser.find_element(By.CSS_SELECTOR, 'button[data-testid="send-button"]')
        if safe_click_element(browser, send_btn):
            print("📤 Question generation prompt sent")
        else:
            textarea.send_keys(Keys.ENTER)
            print("📤 Sent via Enter key")
        
        # Wait for response
        response_text = wait_for_chatgpt_response(browser, wait)
        
        if not response_text or "No response" in response_text:
            print("❌ No response received for question generation")
            return False
        
        print(f"📄 Generated questions received ({len(response_text)} chars)")
        
        # Try to copy response using copy button as fallback
        copied_text = copy_response_text(browser)
        if copied_text and len(copied_text) > len(response_text):
            response_text = copied_text
            print("✅ Using copied text which is more complete")
        
        # Parse the generated questions using primary method
        prompts_by_topic = parse_generated_questions(response_text, topics)
        
        # If primary parsing fails, try alternative method
        if not prompts_by_topic or sum(len(prompts) for prompts in prompts_by_topic.values()) == 0:
            print("❌ Primary parsing failed, trying alternative method...")
            prompts_by_topic = alternative_parse_by_sections(response_text, topics)
        
        # If still no questions, use emergency extraction
        if not prompts_by_topic or sum(len(prompts) for prompts in prompts_by_topic.values()) == 0:
            print("❌ Alternative parsing failed, trying emergency extraction...")
            prompts_by_topic = emergency_question_extraction(response_text, topics)
        
        total_questions = sum(len(prompts) for prompts in prompts_by_topic.values())
        print(f"✅ Parsed {len(prompts_by_topic)} topics with {total_questions} total questions")
        
        # Display the questions
        print("\n" + "="*60)
        print("GENERATED QUESTIONS")
        print("="*60)
        for topic, prompts in prompts_by_topic.items():
            print(f"\nTopic: {topic}")
            print("-" * (len(topic) + 7))
            for i, prompt in enumerate(prompts, 1):
                print(f"{i}. {prompt}")
        
        # AUTOMATICALLY SAVE TO DATABASE
        print("\n💾 AUTOMATICALLY saving to database...")
        saved_count, all_questions = save_questions_to_response_collection(prompts_by_topic, topics, category_id_map)
        print(f"✅ Saved {saved_count} REAL questions to prompts collection")
        
        # Automatically copy to clipboard as backup
        if all_questions:
            clipboard_text = "Generated Questions:\n\n" + "\n".join([f"{i+1}. {q}" for i, q in enumerate(all_questions)])
            if copy_to_clipboard(clipboard_text):
                print("📋 Automatically copied all questions to clipboard as backup")
        
        print("✅ Question generation and auto-save completed successfully!")
        return True
        
    except Exception as e:
        print(f"❌ Error in question generation: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        print("🔄 Closing browser...")
        try:
            browser.quit()
        except:
            pass
        
        # if browser:
        #     browser.quit()
        #     if hasattr(browser, 'display'):
        #         browser.display.stop()
        #     print("🔒 Browser and virtual display closed")




def emergency_question_extraction(response_text, topics):
    prompts_by_topic = {"Extracted Questions": []}
    
    # Look for any line that looks like a real question
    lines = response_text.split('\n')
    
    for line in lines:
        line = line.strip()
        # Match numbered questions with quotes and question marks
        match = re.match(r'^\d+\.\s*["]?(.+[?])["]?$', line)
        if match and len(match.group(1)) > 30:
            question = match.group(1)
            if question.startswith('"') and question.endswith('"'):
                question = question[1:-1]
            prompts_by_topic["Extracted Questions"].append(question)
            print(f"   🆘 Emergency extracted: {question[:60]}...")
    
    return prompts_by_topic



def copy_to_clipboard(text):
    try:
        pyperclip.copy(text)
        return True
    except Exception as e:
        print(f"❌ Failed to copy to clipboard: {e}")
        return False



def main():
    print("🎯 ChatGPT Question Generator")
    print("="*40)
    print("AUTO-SAVE MODE: All REAL questions will be saved to database automatically")
    
    success = generate_questions_with_chatgpt()
    
    if success:
        print("\n🎉 Question generation completed successfully!")
        print("💾 All REAL questions saved to database automatically")
        print("📋 Questions also copied to clipboard as backup")
    else:
        print("\n❌ Question generation failed")

if __name__ == "__main__":
    main()