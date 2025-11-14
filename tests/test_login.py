# tests/test_login.py
import os
import time
import datetime
import pytest
import allure
from dotenv import load_dotenv
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import ElementNotInteractableException, TimeoutException

load_dotenv()  # loads EBAY_EMAIL & EBAY_PASSWORD from project root .env

# Config
CAPTCHA_WAIT_TIMEOUT_SECONDS = 180   # how long to wait for manual CAPTCHA (adjust as needed)
CAPTCHA_POLL_INTERVAL = 3            # poll interval while waiting
EMAIL_RETRY_ON_OOPS = True
VERIFY_LOGIN_TIMEOUT = 20            # strict verification wait for account UI


def _has_captcha(driver):
    """Heuristic detection of captcha / verification step"""
    try:
        if driver.find_elements(By.CSS_SELECTOR, "iframe[src*='hcaptcha'], iframe[src*='recaptcha']"):
            return True
        body = ""
        try:
            body = (driver.find_element(By.TAG_NAME, "body").text or "").lower()
        except Exception:
            body = ""
        if any(token in body for token in ("please verify yourself", "please verify", "verify yourself", "security check", "select the images", "i am not a robot")):
            return True
        if driver.find_elements(By.CSS_SELECTOR, ".h-captcha, .h-captcha-checkbox, .g-recaptcha, .captcha"):
            return True
    except Exception:
        return False
    return False


def _email_oops_present(driver):
    try:
        el = driver.find_elements(By.XPATH, "//*[contains(., \"Oops, that's not a match\") or contains(., \"Oops, that isn't a match\") or contains(., 'not a match')]")
        return bool(el)
    except Exception:
        return False


def _verify_logged_in_strict(driver, timeout=VERIFY_LOGIN_TIMEOUT):
    """
    Strict verification that the user is logged in:
      - Must find a visible account element (Account button, My eBay) within timeout
      - And current URL should not contain 'signin'
    Returns True only if confident.
    """
    try:
        wait = WebDriverWait(driver, timeout)
        # Wait for any of the account UI elements to be visible
        wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "button[aria-label*='Account'], a[title*='My eBay'], #gh-ug")))
        # also ensure url moved away from signin
        time.sleep(0.5)
        cur = ""
        try:
            cur = driver.current_url.lower()
        except Exception:
            cur = ""
        if "signin" in cur:
            return False
        return True
    except Exception:
        return False


def _save_debug(driver, prefix="login"):
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    png = f"tests/{prefix}_screenshot_{ts}.png"
    html = f"tests/{prefix}_page_{ts}.html"
    try:
        driver.save_screenshot(png)
    except Exception:
        try:
            with open(png, "wb") as f:
                f.write(driver.get_screenshot_as_png())
        except Exception:
            pass
    try:
        with open(html, "w", encoding="utf-8") as f:
            f.write(driver.page_source)
    except Exception:
        pass
    return png, html


@allure.epic("E-Commerce Testing")
@allure.feature("User Login")
@allure.story("Login functionality verification (strict)")
@allure.severity(allure.severity_level.CRITICAL)
@allure.title("Verify user login on eBay (strict — fail on CAPTCHA/loop)")
def test_user_login(setup_driver):
    """
    Strict login test:
      - reads credentials from .env
      - attempts login, handles captcha by waiting (manual) up to CAPTCHA_WAIT_TIMEOUT_SECONDS
      - verifies success strictly; if not successful -> fail with screenshot + page html
    """
    driver = setup_driver
    wait = WebDriverWait(driver, 15)

    EMAIL = os.getenv("EBAY_EMAIL")
    PASSWORD = os.getenv("EBAY_PASSWORD")

    if not EMAIL or not PASSWORD:
        pytest.skip("⚠️ Please set EBAY_EMAIL and EBAY_PASSWORD in your .env file.")

    try:
        # navigate to signin
        driver.get("https://signin.ebay.com/")
        wait.until(EC.presence_of_element_located((By.ID, "userid")))
    except Exception:
        pytest.fail("Could not open eBay signin page or userid field not present.")

    # enter email and click continue (robust)
    def enter_email():
        try:
            el = driver.find_element(By.ID, "userid")
            try:
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
            except Exception:
                pass
            try:
                el.clear()
            except Exception:
                pass
            el.send_keys(EMAIL)
            try:
                btn = driver.find_element(By.ID, "signin-continue-btn")
                try:
                    btn.click()
                except Exception:
                    driver.execute_script("arguments[0].click();", btn)
            except Exception:
                # fallback to submit
                try:
                    el.submit()
                except Exception:
                    pass
        except Exception:
            pytest.fail("Could not find or interact with email input on signin page.")

    enter_email()
    time.sleep(1)

    # If captcha/verification occurs — wait for manual solve (but be strict)
    if _has_captcha(driver):
        print("⚠️ CAPTCHA detected after entering email. Please solve it manually in the opened browser.")
        start = time.time()
        solved = False
        while time.time() - start < CAPTCHA_WAIT_TIMEOUT_SECONDS:
            if not _has_captcha(driver):
                # sometimes after solving captcha, the signin page may reload — break to re-evaluate
                solved = True
                break
            time.sleep(CAPTCHA_POLL_INTERVAL)
        if not solved:
            png, html = _save_debug(driver, prefix="login_captcha")
            allure.attach.file(png, name="captcha_screenshot", attachment_type=allure.attachment_type.PNG)
            allure.attach.file(html, name="captcha_page", attachment_type=allure.attachment_type.HTML)
            pytest.fail(f"CAPTCHA detected and not solved within {CAPTCHA_WAIT_TIMEOUT_SECONDS} seconds. Saved {png} and {html} as evidence.")

    # If "Oops" banner present — do a controlled retry once (but do not treat retry as success)
    if _email_oops_present(driver) and EMAIL_RETRY_ON_OOPS:
        print("🔁 Email error banner seen — retrying email once slowly.")
        time.sleep(1)
        enter_email()
        time.sleep(1)

    # Wait for password field (if not present, fail)
    try:
        wait.until(EC.presence_of_element_located((By.ID, "pass")))
    except Exception:
        # If there's no password field, bail and capture evidence
        png, html = _save_debug(driver, prefix="login_no_pass")
        allure.attach.file(png, name="no_pass_screenshot", attachment_type=allure.attachment_type.PNG)
        allure.attach.file(html, name="no_pass_page", attachment_type=allure.attachment_type.HTML)
        pytest.fail("Password step not visible after email entry. See saved screenshot and page HTML.")

    # Enter password (robust) and submit
    try:
        pw = driver.find_element(By.ID, "pass")
        try:
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", pw)
        except Exception:
            pass
        try:
            pw.clear()
            pw.send_keys(PASSWORD)
        except ElementNotInteractableException:
            # fallback JS setter
            driver.execute_script("""
                const el = arguments[0]; const v = arguments[1];
                el.value = v;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            """, pw, PASSWORD)
    except Exception:
        png, html = _save_debug(driver, prefix="login_pw_find_failed")
        allure.attach.file(png, name="pw_find_failed", attachment_type=allure.attachment_type.PNG)
        allure.attach.file(html, name="pw_find_failed_html", attachment_type=allure.attachment_type.HTML)
        pytest.fail("Could not find or populate password field.")

    # Click sign in button reliably
    try:
        try:
            sign_in_btn = driver.find_element(By.ID, "sgnBt")
        except Exception:
            sign_in_btn = driver.find_element(By.XPATH, "//button[@type='submit' or contains(., 'Sign in')]")
        try:
            sign_in_btn.click()
        except Exception:
            driver.execute_script("arguments[0].click();", sign_in_btn)
    except Exception:
        png, html = _save_debug(driver, prefix="login_click_failed")
        allure.attach.file(png, name="login_click_failed", attachment_type=allure.attachment_type.PNG)
        allure.attach.file(html, name="login_click_failed_html", attachment_type=allure.attachment_type.HTML)
        pytest.fail("Could not click Sign in button.")

    # Now strictly verify logged in
    if _verify_logged_in_strict(driver, timeout=VERIFY_LOGIN_TIMEOUT):
        # success: save screenshot for proof
        try:
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            s = f"tests/login_success_{ts}.png"
            driver.save_screenshot(s)
            allure.attach.file(s, name="login_success", attachment_type=allure.attachment_type.PNG)
            print("✅ Login successful — saved screenshot:", s)
        except Exception:
            pass
        assert True
    else:
        png, html = _save_debug(driver, prefix="login_failed_final")
        allure.attach.file(png, name="login_failed_final_screenshot", attachment_type=allure.attachment_type.PNG)
        allure.attach.file(html, name="login_failed_final_html", attachment_type=allure.attachment_type.HTML)
        pytest.fail("Login failed — account UI not detected after sign-in attempt. See saved screenshot + HTML for evidence.")