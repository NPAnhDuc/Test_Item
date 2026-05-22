import streamlit as st
import pandas as pd
import google.generativeai as genai
import json
import os
import requests
import re
import io
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# ====================== CONFIG (Giữ nguyên từ app2.py) ======================
st.set_page_config(
    page_title="QCD_tool - Create Test Item",
    page_icon="📊",
    layout="wide"
)

# ====================== GEMINI SETUP (Đã loại bỏ vì không dùng AI) ======================
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel('gemini-2.5-flash', generation_config={"temperature": 0})

# ====================== JIRA CONFIG (Lấy nguyên từ app2.py) ======================
JIRA_URL      = os.getenv("JIRA_URL", "").rstrip("/")
JIRA_TOKEN    = os.getenv("JIRA_API_TOKEN", "")

JIRA_HEADERS = {
    "Authorization": f"Bearer {JIRA_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# ====================== SETUP SESSION VỚI RETRY ======================
def create_jira_session():
    session = requests.Session()
    # Thiết lập cơ chế thử lại khi gặp lỗi kết nối hoặc lỗi server tạm thời
    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[500, 502, 503, 504],
        raise_on_status=False
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(JIRA_HEADERS)
    return session

jira_session = create_jira_session()

def get_department_ai(test_items: list):
    """Sử dụng AI để phân loại Department dựa trên danh sách Test Items."""
    try:
        # Đọc danh sách Department từ file
        dept_file_path = r"d:\Vinfast\create_testitem\mục\Source of Issue.txt"
        with open(dept_file_path, "r", encoding="utf-8") as f:
            valid_departments = [line.strip() for line in f.readlines() if line.strip() and line.strip() != "None"]

        if not test_items:
            return {}

        prompt = f"""
        Bạn là một chuyên gia phân tích dữ liệu kiểm thử.
        DANH SÁCH DEPARTMENT HỢP LỆ:
        {valid_departments}

        DANH SÁCH TEST ITEMS CẦN PHÂN LOẠI:
        {test_items}

        NHIỆM VỤ:
        Với mỗi Test Item, hãy chọn ra một Department phù hợp nhất từ danh sách hợp lệ phía trên.
        Chỉ chọn chính xác tên trong danh sách. Nếu không chắc chắn, hãy chọn 'Others …( EXTERNAL AGENCIES -IDIADA, ARAI)'.

        YÊU CẦU ĐẦU RA (Chỉ trả về JSON thuần):
        {{ "Tên Test Item": "Tên Department" }}
        """
        
        response = model.generate_content(prompt)
        text = response.text.strip()
        if "```json" in text: text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text: text = text.split("```")[1].strip()
        
        return json.loads(text)
    except Exception as e:
        st.error(f"⚠️ Lỗi phân loại AI: {str(e)}")
        return {}

# ====================== HÀM XỬ LÝ JIRA ======================
def extract_issue_keys(input_str: str) -> list:
    """Trích xuất tất cả Issue Keys từ văn bản."""
    key_pattern = r'([A-Z][A-Z0-9]+-[0-9]+)'
    # Tìm tất cả các mã khớp và loại bỏ trùng lặp
    keys = re.findall(key_pattern, input_str)
    return list(dict.fromkeys(keys)) # Giữ thứ tự và loại bỏ trùng

def fetch_single_jira_issue(issue_key: str):
    """Gọi API lấy thông tin chi tiết của 1 issue."""
    url = f"{JIRA_URL}/rest/api/2/issue/{issue_key}"
    # Sử dụng session thay vì requests.get trực tiếp
    resp = jira_session.get(url, verify=False, timeout=30)
    
    if resp.status_code == 200:
        return resp.json()
    elif resp.status_code == 404:
        raise Exception(f"❌ Không tìm thấy Issue: {issue_key}")
    elif resp.status_code == 401:
        raise Exception("❌ Lỗi xác thực Jira. Kiểm tra lại Token trong .env")
    else:
        raise Exception(f"❌ Lỗi Jira API {resp.status_code}: {resp.text[:200]}")

# ====================== GIAO DIỆN ======================
st.title("📊 Trích xuất dữ liệu Jira thành bảng")
st.markdown("Dán đường link Jira để lấy thông tin và định dạng thành bảng theo yêu cầu.")
st.info("💡 Bạn có thể dán nhiều link hoặc mã Issue cùng lúc. Hệ thống sẽ tự lấy cả Sub-tasks nếu có.")

jira_input = st.text_area("Jira Issue Links hoặc Keys", placeholder="Ví dụ:\nhttps://tms.vinfast.vn/browse/VFM-591822\nVFM-591823", height=150)
include_subtasks = st.checkbox("Tự động lấy các Sub-tasks của Issue", value=True)

if st.button("🚀 Trích xuất dữ liệu", type="primary"):
    if not jira_input:
        st.warning("Vui lòng nhập link hoặc mã Issue!")
    else:
        input_keys = extract_issue_keys(jira_input)
        
        if not input_keys:
            st.error("❌ Không tìm thấy mã Issue nào hợp lệ.")
            st.stop()
            
        all_results = []
        processed_keys = set()
        
        with st.spinner(f"⏳ Đang xử lý {len(input_keys)} Issue gốc..."):
            try:
                for key in input_keys:
                    if key in processed_keys: continue
                    
                    # Lấy thông tin issue chính
                    main_issue = fetch_single_jira_issue(key)
                    fields = main_issue.get("fields", {})
                    
                    # Gom danh sách các issue cần đưa vào bảng (Issue chính + Subtasks nếu có)
                    issues_to_process = [main_issue]
                    
                    if include_subtasks:
                        subtasks = fields.get("subtasks", [])
                        for stak in subtasks:
                            # Fetch chi tiết subtask để lấy Description
                            issues_to_process.append(fetch_single_jira_issue(stak['key']))

                    for issue in issues_to_process:
                        i_key = issue.get("key")
                        if i_key in processed_keys: continue
                        
                        i_fields = issue.get("fields", {})
                        i_summary = i_fields.get("summary", "")
                        i_description = i_fields.get("description", "") or ""
                        
                        # Tách Description thành các dòng riêng biệt
                        # Chỉ lọc lấy những dòng có định dạng tương tự [FPT]...[FRS...]
                        description_lines = [
                            line.strip() 
                            for line in i_description.split('\n') 
                            if line.strip() and ("[FRS" in line or "[FPT]" in line)
                        ]

                        for line in description_lines:
                            all_results.append({
                                "Test Item": line, # Lấy thông tin từ các dòng [FRS...] đưa lên đầu
                                "Description": f"FRS Name {i_summary}", # Chuyển FRS Name + Summary vào đây
                                "PIC": "",
                                "Label": "",
                                "MasterTest": "",
                                "Department": "PENDING", # Sẽ được AI update sau
                                "Category": "CCB Validation",
                                "Domain": "ccb",
                                "Original FIP": "",
                                "Total TCs": "",
                                "Apply Test": "",
                                "Current FIP": "",
                                "Other Ref": ""
                            })
                        processed_keys.add(i_key)

                # --- AI Phân loại Department ---
                if all_results:
                    with st.spinner("🤖 AI đang phân tích Department..."):
                        unique_items = list(set([r["Test Item"] for r in all_results]))
                        mapping = get_department_ai(unique_items)
                        for row in all_results:
                            row["Department"] = mapping.get(row["Test Item"], "Others …( EXTERNAL AGENCIES -IDIADA, ARAI)")

                output_df = pd.DataFrame(all_results)
                
                st.success(f"✅ Đã trích xuất thành công {len(output_df)} dòng dữ liệu!")
                
                st.markdown(f"### 📋 Kết quả ({len(output_df)} dòng)")
                st.dataframe(output_df, use_container_width=True)
                
                buffer = io.BytesIO()
                with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
                    output_df.to_excel(writer, index=False, sheet_name='JiraData')
                
                st.download_button(
                    label="📥 Tải về file Excel",
                    data=buffer.getvalue(),
                    file_name=f"jira_data_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
            
            except Exception as e:
                st.error(str(e))

st.caption("Powered by Jira Server API")