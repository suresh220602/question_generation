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


def debug_response_structure(response_text):
    """
    Debug function to understand the structure of ChatGPT's response
    """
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
    """
    AGGRESSIVE extraction - captures ALL possible questions without filtering
    """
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


def parse_generated_questions_capture_all(response_text, topics):
    """
    Main parsing function that captures ALL questions
    """
    print("🎯 Starting CAPTURE ALL parsing process...")
    
    # Debug the response structure first
    debug_response_structure(response_text)
    
    # Use aggressive extraction to get ALL questions
    prompts_by_topic = extract_all_questions_aggressively(response_text, topics)
    
    total_questions = sum(len(prompts) for prompts in prompts_by_topic.values())
    if total_questions == 0:
        print("❌ No questions found! Showing raw response:")
        print(response_text[:1000])
    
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
                
                # Save ALL questions - NO FILTERING
                question_doc = {
                    'question': prompt_text,
                    'feature_topic_id': topic_id,
                    'category_id': category_id,
                }
                
                # Save to response collection
                result = response_collection.insert_one(question_doc)
                saved_count += 1
                all_questions.append(prompt_text)
                print(f"💾 Saved ALL (ID: {result.inserted_id}): {prompt_text[:50]}...")
        
        return saved_count, all_questions
    except Exception as e:
        print(f"❌ Database save failed: {e}")
        return 0, []


def copy_to_clipboard(text):
    try:
        pyperclip.copy(text)
        return True
    except Exception as e:
        print(f"❌ Failed to copy to clipboard: {e}")
        return False


def generate_questions_with_chatgpt():
    print("🚀 Starting question generation...")
    
    # Get data for question generation with IDs
    topics, categories, category_id_map = setup_mongodb_question_generation()
    
    if not topics or not categories:
        print("❌ No topics or categories found")
        return False
    
    print(f"📝 Topics: {len(topics)}")
    print(f"🏷️ Categories: {len(categories)}")
    
    # Generate prompt (using original prompt format)
    question_prompt = generate_question_prompt(topics, categories)
    print(f"📋 Prompt length: {len(question_prompt)} characters")
    print("📋 Generated prompt:")
    print("-" * 40)
    print(question_prompt[:500] + "..." if len(question_prompt) > 500 else question_prompt)
    print("-" * 40)
    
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
        
        # Parse ALL questions - NO FILTERING
        prompts_by_topic = parse_generated_questions_capture_all(response_text, topics)
        
        total_questions = sum(len(prompts) for prompts in prompts_by_topic.values())
        print(f"✅ Captured {len(prompts_by_topic)} topics with {total_questions} total questions")
        
        # Display the questions
        print("\n" + "="*60)
        print("ALL CAPTURED QUESTIONS")
        print("="*60)
        for topic, prompts in prompts_by_topic.items():
            print(f"\nTopic: {topic}")
            print("-" * (len(topic) + 7))
            for i, prompt in enumerate(prompts, 1):
                print(f"{i}. {prompt}")
        
        # SAVE ALL TO DATABASE
        print("\n💾 SAVING ALL QUESTIONS to database...")
        saved_count, all_questions = save_questions_to_response_collection(prompts_by_topic, topics, category_id_map)
        print(f"✅ Saved {saved_count} ALL questions to prompts collection")
        
        # Automatically copy to clipboard as backup
        if all_questions:
            clipboard_text = "All Captured Questions:\n\n" + "\n".join([f"{i+1}. {q}" for i, q in enumerate(all_questions)])
            if copy_to_clipboard(clipboard_text):
                print("📋 Automatically copied ALL questions to clipboard as backup")
        
        print("✅ Question capture and save completed successfully!")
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


def main():
    print("🎯 ChatGPT Question Generator - CAPTURE ALL MODE")
    print("="*60)
    print("FEATURES:")
    print("✅ Captures ALL questions without filtering")
    print("✅ No question validation - saves everything")
    print("✅ Aggressive extraction methods")
    print("✅ Debug output to see what's captured")
    print("✅ Auto-save ALL to database")
    print("="*60)
    
    success = generate_questions_with_chatgpt()
    
    if success:
        print("\n🎉 Question capture completed successfully!")
        print("💾 ALL questions saved to database")
        print("📋 All questions copied to clipboard as backup")
    else:
        print("\n❌ Question capture failed")
        print("💡 Check the debug output above for details")


if __name__ == "__main__":
    main()