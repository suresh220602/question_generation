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
import os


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


def save_response_to_file(response_text, filename_prefix="chatgpt_response"):
    """Save the response text to a file with timestamp"""
    # Create responses directory if it doesn't exist
    if not os.path.exists("responses"):
        os.makedirs("responses")
    
    # Generate filename with timestamp
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"responses/{filename_prefix}_{timestamp}.txt"
    
    try:
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(response_text)
        print(f"💾 Response saved to: {filename}")
        return filename
    except Exception as e:
        print(f"❌ Failed to save response to file: {e}")
        return None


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
        
        # Save response to file
        saved_file = save_response_to_file(response_text)
        
        if saved_file:
            print(f"✅ Response saved to {saved_file}")
            print("📝 You can now run the separate parser script to process this file")
        else:
            print("❌ Failed to save response file")
        
        # Also display first 1000 characters for quick verification
        print("\n📄 Response preview:")
        print("-" * 50)
        print(response_text[:1000] + "..." if len(response_text) > 1000 else response_text)
        print("-" * 50)
        
        return saved_file  # Return the filename for processing
        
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
    print("🎯 ChatGPT Question Generator - RESPONSE SAVER MODE")
    print("="*60)
    print("FEATURES:")
    print("✅ Saves raw ChatGPT response to text file")
    print("✅ Separate parsing script for reliability")
    print("✅ No database operations in scraping phase")
    print("✅ Easy debugging with saved files")
    print("="*60)
    
    saved_file = generate_questions_with_chatgpt()
    
    if saved_file:
        print(f"\n🎉 Response saved successfully!")
        print(f"💾 File: {saved_file}")
        print("\n📝 Next steps:")
        print("1. Run the separate parser script: python parse_response.py")
        print("2. Or specify file: python parse_response.py --file responses/your_file.txt")
    else:
        print("\n❌ Failed to save response")


if __name__ == "__main__":
    main()