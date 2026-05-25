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

# ====================== CUSTOM CSS (From app2.py) ======================
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap');
    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
    .main { background-color: #f8fafc; }
    .main-header { font-size: 32px; font-weight: 700; color: #1e293b; margin-bottom: 10px; letter-spacing: -1px; }
    .stButton>button { width: 100%; border-radius: 8px; font-weight: 600; height: 45px; transition: all 0.2s; }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; }
    .stTabs [data-baseweb="tab"] { 
        background-color: #f1f5f9; border-radius: 8px 8px 0 0; padding: 10px 20px; color: #64748b;
    }
    .stTabs [aria-selected="true"] { background-color: #3b82f6 !important; color: white !important; }
    .metric-card { 
        background: white; padding: 20px; border-radius: 12px; text-align: center; 
        box-shadow: 0 1px 3px rgba(0,0,0,0.1); border-top: 4px solid #3b82f6;
    }
    .metric-num { font-size: 28px; font-weight: 700; color: #1e293b; }
    .metric-label { font-size: 13px; color: #64748b; text-transform: uppercase; font-weight: 600; }
    .section-header { 
        background: #f1f5f9; padding: 4px 12px; border-radius: 6px; 
        color: #475569; font-weight: 700; font-size: 14px; margin-top: 20px; margin-bottom: 10px;
    }
    .mandatory { color: #ef4444; font-weight: 700; }
    .stExpander { border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 10px; }
</style>
""", unsafe_allow_html=True)

st.markdown('<h1 class="main-header">📝 QCD_tool — Quản Lý Test Item</h1>', unsafe_allow_html=True)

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
    "X-Atlassian-Token": "no-check",
    "X-Requested-With": "XMLHttpRequest"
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

# ====================== HÀM PARSE MUC.TXT ======================
def parse_muc_config(file_path):
    """Đọc file muc.txt và chuyển thành dictionary các options."""
    config = {}
    if not os.path.exists(file_path):
        return config
    
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            
        # Sử dụng regex để tìm các cặp Key = "Value" hoặc Key = "List..."
        # Pattern này bắt được cả các khối text nhiều dòng trong ngoặc kép
        matches = re.findall(r'([^=\n]+)\s*=\s*"(.*?)"', content, re.DOTALL)
        
        for key, value in matches:
            key = key.strip()
            # Tách dòng nếu value có nhiều dòng
            lines = [l.strip() for l in value.split('\n') if l.strip()]
            
            if not lines:
                config[key] = ""
            elif len(lines) == 1 and "Date" not in lines[0]:
                config[key] = lines[0]
            elif "Date" in lines[0]:
                config[key] = "DATE_TYPE"
            else:
                config[key] = lines
        return config
    except Exception as e:
        st.error(f"Lỗi đọc file muc.txt: {e}")
        return {}

MUC_CONFIG = parse_muc_config(r"d:\Vinfast\create_testitem\test\muc.txt")

# ====================== TEMPLATE CONFIG ======================
TEMPLATE_PATH = r"D:\Vinfast\create_testitem\Test_Data_Structure_V3.xlsx"
TRAIN_DATA_PATH = r"D:\Vinfast\create_testitem\Data_train.xlsx"

def get_template_headers():
    """Lấy danh sách các cột từ file template Excel."""
    default_headers = [
        "Project", "Test Item", "Description", "PIC", "Label", "MasterTest", "Department", 
        "Category", "Domain", "Original FIP", "Total TCs", "Apply Test", 
        "Current FIP", "Other Ref"
    ]
    if os.path.exists(TEMPLATE_PATH):
        try:
            # Chỉ đọc header để lấy cấu trúc cột
            df_temp = pd.read_excel(TEMPLATE_PATH, nrows=0)
            if not df_temp.columns.empty:
                return list(df_temp.columns)
        except Exception as e:
            st.warning(f"⚠️ Không thể đọc header từ template: {e}. Sử dụng cột mặc định.")
    return default_headers

# ====================== HÀM XỬ LÝ AI ======================
def process_jira_with_ai(jira_issues: list, columns: list):
    """Sử dụng AI để trích xuất dữ liệu từ Jira và ánh xạ vào các cột của template."""
    try:
        dept_file_path = r"d:\Vinfast\create_testitem\mục\Source of Issue.txt"
        valid_departments = []
        with open(dept_file_path, "r", encoding="utf-8") as f:
            valid_departments = [line.strip() for line in f.readlines() if line.strip() and line.strip() != "None"]

        prompt = f"""
        Bạn là chuyên gia phân tích dữ liệu kiểm thử. Nhiệm vụ của bạn là quét phần 'Description' của Jira Issues để trích xuất các dòng Test Item hoặc Bug Fix quan trọng.
        
        QUY TẮC LỌC DỮ LIỆU:
        - Nhận diện các dòng mô tả Test Item. Đặc điểm nhận dạng quan trọng nhất là dòng đó thường kết thúc bằng một hoặc nhiều mã Jira (ví dụ: LIMO-20957, CCB-22466, LIMORHD-4798).
        - Dòng có thể bắt đầu bằng các tiền tố: [FPT], EE_TnV_, [IN-REGION], [VF MPV 7], hoặc thậm chí không có tiền tố ngoặc vuông nào.
        - Ví dụ các dòng cần trích xuất:
          1. "Abnormal Outside temp display on MHU - fix by ignore unrealistic temperature value LIMO-20957, CCB-22466"
          2. "[FPT][VF MPV 7] [INDIA] [FRS 37A.9.7.0v2] Dome Lamp doesn't turn off immediately... LIMORHD-4798"
          3. "EE_TnV_[VF MPV7_RHD_FRS 37A.9.7.0_V2][INDIA + INDO][VIN7405] Follow CCB-19427... LIMORHD-4757"
          4. "[IN-REGION] [MPV7_FRS 37A.9.7.0.TPV2] [INDIA] Body Function: Windows doesn't stop... LIMORHD-5208"
          5. "[VF MPV 7][INDIA] [FRS 37A.9.7.0v2] After pressed on the 'Turn alarm off'... LIMORHD-4944"
        - BỎ QUA các dòng thảo luận thông thường không chứa mã Jira ở cuối hoặc không có cấu trúc mô tả lỗi/tính năng.
        
        NHIỆM VỤ ÁNH XẠ:
        1. Điền thông tin vào các cột: {columns}.
        2. Cột 'Test Item': Điền trọn vẹn nội dung dòng đã trích xuất.
        3. Cột 'Project': Luôn điền giá trị mặc định là 'EEQ Master Test (EMT)'.
        4. Cột 'PIC': Luôn điền giá trị mặc định là ' ở cuối dòng (ví dụ: LIMO-20957, CCB-22466).
        6. Cột 'Description': Lấy đầy đủ nội dung mô tả chi tiết của item đó. Nếu có tiêu đề chung (ví dụ: "Verify tính năng..."), hãy gộp tiêu đề đó với toàn bộ danh sách chi tiết bên dưới để nội dung đầy đủ ý nghĩa, tuyệt đối không được cắt bỏ bất kỳ dòng nào.
        7. Cột 'Department': Phải chọn 1 giá trị phù hợp nhất từ danh sách: {valid_departments}.
        8. Các cột còn lại: Phân tích nội dung dòng đó để điền giá trị phù hợp nhất hoặc để trống nếu không có thông tin.

        ĐẦU RA: Trả về một list JSON objects.

        DỮ LIỆU JIRA CẦN QUÉT:
        {json.dumps(jira_issues, ensure_ascii=False)}
        """
        response = model.generate_content(prompt[:30000]) # Giới hạn dữ liệu gửi đi
        text = response.text.strip()
        if "```json" in text: text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text: text = text.split("```")[1].strip()
        
        return json.loads(text)
    except Exception as e:
        st.error(f"⚠️ Lỗi phân loại AI: {str(e)}")
        return []

# ====================== HÀM XỬ LÝ JIRA ======================
def extract_issue_keys(input_str: str) -> list:
    """Trích xuất tất cả Issue Keys từ văn bản."""
    key_pattern = r'([A-Z][A-Z0-9]+-[0-9]+)'
    # Tìm tất cả các mã khớp và loại bỏ trùng lặp
    keys = re.findall(key_pattern, input_str)
    return list(dict.fromkeys(keys)) # Giữ thứ tự và loại bỏ trùng

def get_jira_field_metadata():
    """Lấy metadata của tất cả các field từ Jira để map động theo Tên hiển thị."""
    try:
        url = f"{JIRA_URL}/rest/api/2/field"
        resp = jira_session.get(url, verify=False, timeout=20)
        if resp.status_code == 200:
            # Tạo dictionary mapping: { "tên trường thấp": {id, type} }
            return {f["name"].lower(): {"id": f["id"], "type": f.get("schema", {}).get("type", "string")} 
                    for f in resp.json()}
        return {}
    except:
        return {}

def build_jira_payload(manual_data: dict, field_meta: dict):
    """Xây dựng payload cho Jira dựa trên mapping động từ tên trường."""
    fields_payload = {}
    
    # 1. Các trường hệ thống cố định
    system_map = {
        "summary": "summary",
        "test item": "summary",
        "description": "description",
        "priority": "priority",
        "labels": "labels",
        "assignee": "assignee",
        "pic": "assignee",
        "security level": "security",
        "resolution": "resolution",
        "project": "project",
        "issue type": "issuetype"
    }

    for config_key, val in manual_data.items():
        # Bỏ qua nếu giá trị trống, "None", hoặc "nan"
        val_str_raw = str(val).strip()
        if not val_str_raw or val_str_raw.lower() in ["nan", "none", "null"]:
            continue
            
        clean_key = config_key.replace("*", "").strip().lower()
        
        # Tìm ID trường từ metadata dựa trên tên bạn điền trên Web/Excel
        field_info = field_meta.get(clean_key)
        target_id = system_map.get(clean_key) or (field_info["id"] if field_info else None)

        if not target_id:
            continue

        # Định dạng dữ liệu dựa trên loại trường (schema type) của Jira
        field_type = field_info["type"] if field_info else "string"
        
        if target_id in ["summary", "description"]:
            fields_payload[target_id] = str(val)
        elif target_id == "priority" or target_id == "security" or target_id == "resolution":
            fields_payload[target_id] = {"name": str(val)}
        elif target_id == "assignee":
            fields_payload[target_id] = {"name": str(val)}
        elif target_id == "issuetype":
            fields_payload["issuetype"] = {"name": str(val)}
        elif target_id == "project":
            val_str = str(val)
            project_key = val_str.split("(")[1].split(")")[0] if "(" in val_str else val_str
            fields_payload["project"] = {"key": project_key}
        elif target_id == "labels":
            fields_payload[target_id] = [l.strip() for l in str(val).replace(",", " ").split() if l.strip()]
        elif field_type == "number":
            try:
                # Chuyển đổi sang float. Nếu input không phải số, bỏ qua để tránh lỗi Jira 400
                val_str = str(val).replace(',', '').strip()
                if val_str:
                    fields_payload[target_id] = float(val_str)
            except (ValueError, TypeError):
                # Tuyệt đối không gửi giá trị chuỗi vào trường kiểu Number
                pass
        elif field_type == "option": # Dropdown đơn
            fields_payload[target_id] = {"value": str(val)}
        elif field_type == "array":
            # Xử lý cho các trường danh sách (Multi-select hoặc Multi-string)
            if field_info and field_info.get("id", "").startswith("customfield_"):
                # Nếu lỗi báo 'string expected', ta gửi mảng chuỗi. 
                # Nếu là multi-select thông thường, Jira thường chấp nhận object.
                # Ở đây ta ưu tiên gửi mảng chuỗi để fix lỗi 12805
                fields_payload[target_id] = [str(val)]
            else:
                fields_payload[target_id] = [str(val)]
        elif field_type == "user":
            fields_payload[target_id] = {"name": str(val)}
        else:
            # Mặc định (Date, Number, String)
            fields_payload[target_id] = str(val)
            
    return fields_payload

def create_jira_issue(manual_data: dict):
    """Gửi yêu cầu tạo Issue lên Jira dựa trên dữ liệu form."""
    url = f"{JIRA_URL}/rest/api/2/issue"
    field_meta = get_jira_field_metadata()
    
    fields = build_jira_payload(manual_data, field_meta)
    
    # Đảm bảo luôn có Project và Issue Type tối thiểu
    if "project" not in fields: fields["project"] = {"key": "EMT"}
    if "issuetype" not in fields: fields["issuetype"] = {"name": "Test Item"}

    payload = {"fields": fields}
    resp = jira_session.post(url, json=payload, verify=False, timeout=30)
    
    if resp.status_code == 201:
        return resp.json()
    else:
        raise Exception(f"❌ Lỗi tạo Jira: {resp.status_code} - {resp.text}")

def update_jira_issue(issue_key: str, manual_data: dict):
    """Gửi yêu cầu cập nhật Issue lên Jira dựa trên dữ liệu form."""
    url = f"{JIRA_URL}/rest/api/2/issue/{issue_key}"
    field_meta = get_jira_field_metadata()
    
    payload = {
        "fields": build_jira_payload(manual_data, field_meta)
    }

    resp = jira_session.put(url, json=payload, verify=False, timeout=30)
    
    if resp.status_code == 204:
        return True
    else:
        # Jira trả về 204 nếu cập nhật thành công, ngược lại là lỗi
        raise Exception(f"❌ Lỗi cập nhật Jira: {resp.status_code} - {resp.text}")

def delete_jira_issue(issue_key: str):
    """Gửi yêu cầu xóa Issue khỏi Jira."""
    url = f"{JIRA_URL}/rest/api/2/issue/{issue_key}"
    resp = jira_session.delete(url, verify=False, timeout=30)
    
    if resp.status_code == 204:
        return True
    else:
        raise Exception(f"❌ Lỗi xóa Jira: {resp.status_code} - {resp.text}")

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
tab_extract, tab_update, tab_manual, tab_delete = st.tabs(["🔍 Trích xuất từ Jira", "🔧 Cập nhật Test Item", "📝 Tạo thủ công (muc.txt)", "🗑️ Xóa Test Item"])

# Thêm công cụ tìm ID vào Sidebar
with st.sidebar:
    st.markdown("---")
    st.markdown("🔍 **Công cụ tìm Field ID**")
    if st.button("📋 Liệt kê tất cả Jira Fields"):
        fields_list = get_jira_all_fields()
        if fields_list:
            st.write("Hãy tìm tên trường và copy mã ID (ví dụ: `customfield_12345`) dán vào code:")
            st.dataframe(pd.DataFrame(fields_list), use_container_width=True, height=300)

with tab_extract:
    st.markdown("Dán đường link Jira để lấy thông tin và định dạng thành bảng theo yêu cầu.")
    st.info("💡 Bạn có thể dán nhiều link hoặc mã Issue cùng lúc. Hệ thống sẽ tự lấy cả Sub-tasks nếu có.")

    jira_input = st.text_area("Jira Issue Links hoặc Keys", placeholder="Ví dụ:\nhttps://tms.vinfast.vn/browse/VFM-591822\nVFM-591823", height=150, key="jira_input_area")
    include_subtasks = st.checkbox("Tự động lấy các Sub-tasks của Issue", value=True, key="cb_subtasks")

    if st.button("🚀 Trích xuất dữ liệu", type="primary"):
        if not jira_input:
            st.warning("Vui lòng nhập link hoặc mã Issue!")
        else:
            # Xóa dữ liệu cũ trong session khi bắt đầu trích xuất mới
            if "extracted_df" in st.session_state:
                del st.session_state.extracted_df

            input_keys = extract_issue_keys(jira_input)
            
            if not input_keys:
                st.error("❌ Không tìm thấy mã Issue nào hợp lệ.")
                st.stop()
                
            jira_data_to_ai = []
            processed_keys = set()
            
            headers = get_template_headers()
            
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

                        for iss in issues_to_process:
                            if iss.get("key") not in processed_keys:
                                jira_data_to_ai.append({
                                    "key": iss.get("key"),
                                    "summary": iss.get("fields", {}).get("summary", ""),
                                    "description": iss.get("fields", {}).get("description", "")
                                })
                                processed_keys.add(iss.get("key"))

                    # --- AI Xử lý Mapping theo Template ---
                    final_results = []
                    if jira_data_to_ai:
                        with st.spinner(f"🤖 AI đang ánh xạ dữ liệu vào template: {os.path.basename(TEMPLATE_PATH)}..."):
                            final_results = process_jira_with_ai(jira_data_to_ai, headers)

                    df_processed = pd.DataFrame(final_results)
                    st.session_state.extracted_df = df_processed if not df_processed.empty else pd.DataFrame(columns=headers)
                    st.session_state.orig_keys_count = len(input_keys)

                except Exception as e:
                    st.error(str(e))

    # --- HIỂN THỊ KẾT QUẢ VÀ TÙY CHỌN LƯU FILE ---
    if "extracted_df" in st.session_state:
        output_df = st.session_state.extracted_df
        
        st.markdown("### 📊 Kết quả trích xuất")
        c1, c2, c3 = st.columns(3)
        with c1: st.markdown(f'<div class="metric-card"><div class="metric-label">Tổng số dòng</div><div class="metric-num">{len(output_df)}</div></div>', unsafe_allow_html=True)
        with c2: st.markdown(f'<div class="metric-card"><div class="metric-label">Số Issue gốc</div><div class="metric-num">{st.session_state.orig_keys_count}</div></div>', unsafe_allow_html=True)
        with c3: st.markdown(f'<div class="metric-card" style="border-top-color:#10b981"><div class="metric-label">Trạng thái</div><div class="metric-num" style="color:#10b981">Đã sẵn sàng</div></div>', unsafe_allow_html=True)
        
        # Cho phép sửa trực tiếp và lưu lại vào session state
        output_df = st.data_editor(output_df, use_container_width=True, num_rows="dynamic", key="editor_extract")
        st.session_state.extracted_df = output_df
        
        # Tạo 2 cột để chứa 2 hành động khác nhau
        col_web, col_local = st.columns(2)
        
        with col_web:
            st.markdown("##### 1. Lưu về máy cá nhân")
            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
                output_df.to_excel(writer, index=False, sheet_name='JiraData')
            
            st.download_button(
                label="📥 Tải về file Excel (Web Download)",
                data=buffer.getvalue(),
                file_name=f"jira_data_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True
            )
            
        with col_local:
            st.markdown("##### 2. Cập nhật dữ liệu huấn luyện")
            if st.button("💾 Xác nhận: Nối vào Data_train.xlsx", type="primary", use_container_width=True):
                try:
                    # Nếu file đã tồn tại thì đọc lên và nối thêm, nếu chưa thì tạo mới
                    if os.path.exists(TRAIN_DATA_PATH):
                        existing_df = pd.read_excel(TRAIN_DATA_PATH)
                        updated_df = pd.concat([existing_df, output_df], ignore_index=True)
                    else:
                        updated_df = output_df
                    
                    updated_df.to_excel(TRAIN_DATA_PATH, index=False)
                    st.success(f"✅ Đã lưu thành công! Tổng cộng {len(updated_df)} dòng trong Data_train.xlsx")
                except Exception as e:
                    st.error(f"❌ Lỗi: Không thể ghi file. Hãy kiểm tra xem file {TRAIN_DATA_PATH} có đang mở không?")

with tab_update:
    update_mode = st.radio("Chế độ cập nhật:", ["Cập nhật 1 item", "Cập nhật hàng loạt (Bulk Update)"], horizontal=True)
    st.markdown("---")

    if update_mode == "Cập nhật 1 item":
        st.markdown("### 🔧 Cập nhật Test Item hiện có")
        col_in, col_btn = st.columns([4, 1])
        update_input = col_in.text_input("Mã hoặc Link Issue Jira", placeholder="Ví dụ: EMT-123", key="update_jira_input")
        load_info = col_btn.button("🔍 Load Thông tin", use_container_width=True)

        if load_info and update_input:
            keys = extract_issue_keys(update_input)
            if keys:
                try:
                    with st.spinner(f"⏳ Đang lấy dữ liệu {keys[0]}..."):
                        issue_info = fetch_single_jira_issue(keys[0])
                        st.session_state.update_item_data = issue_info
                        st.session_state.update_key = keys[0]
                        st.success(f"✅ Đã tải thông tin cho {keys[0]}")
                except Exception as e: st.error(str(e))
            else: st.error("Mã Issue không hợp lệ.")

        if "update_item_data" in st.session_state:
            issue_data = st.session_state.update_item_data
            fields = issue_data.get("fields", {})
            st.markdown(f"#### Chỉnh sửa Issue: **{st.session_state.update_key}**")
            with st.form("update_item_form"):
                update_manual_data = {}
                cols = st.columns(2)
                for i, (key, value) in enumerate(MUC_CONFIG.items()):
                    target_col = cols[i % 2]
                    clean_key = key.replace("*", "").strip().lower()
                    current_val = ""
                    if clean_key == "summary": current_val = fields.get("summary", "")
                    elif clean_key == "description": current_val = fields.get("description", "")
                    elif clean_key in ["assignee", "pic"]: current_val = fields.get("assignee", {}).get("name", "") if fields.get("assignee") else ""
                    elif clean_key == "labels": 
                        current_val = fields.get("labels", [])
                        if isinstance(current_val, list): current_val = ", ".join(current_val)
                    
                    if isinstance(value, list):
                        default_idx = value.index(current_val) if current_val in value else 0
                        update_manual_data[key] = target_col.selectbox(f"{key}", options=value, index=default_idx)
                    elif value == "DATE_TYPE":
                        update_manual_data[key] = target_col.date_input(key).strftime("%Y-%m-%d")
                    else:
                        if "Description" in key or "Comments" in key:
                            update_manual_data[key] = target_col.text_area(key, current_val if current_val else "")
                        else:
                            update_manual_data[key] = target_col.text_input(key, current_val if current_val else "")
                if st.form_submit_button("🚀 Cập nhật Jira", type="primary"):
                    try:
                        update_jira_issue(st.session_state.update_key, update_manual_data)
                        st.success(f"✅ Đã cập nhật issue {st.session_state.update_key} thành công!")
                        del st.session_state.update_item_data
                    except Exception as e: st.error(str(e))

    else:
        st.markdown("### 📦 Cập nhật hàng loạt Test Items")
        st.info("Tải lên file Excel chứa cột 'Key' (hoặc mã Jira) để cập nhật hàng loạt các trường.")
        uploaded_update_file = st.file_uploader("Chọn file Excel để cập nhật", type=["xlsx"], key="update_bulk_file")
        
        if uploaded_update_file:
            df_up = pd.read_excel(uploaded_update_file)
            key_col = next((c for c in df_up.columns if str(c).lower() in ['key', 'mã issue', 'issue key', 'jira key', 'jira link']), None)
            
            if not key_col:
                st.error("❌ Không tìm thấy cột 'Key'. Vui lòng kiểm tra lại file Excel.")
            else:
                st.success(f"✅ Đã tìm thấy cột khóa: '{key_col}'")
                df_up = st.data_editor(df_up, use_container_width=True, num_rows="dynamic", key="editor_bulk_update")
                
                if st.button("🚀 Bắt đầu cập nhật hàng loạt", type="primary"):
                    progress_bar = st.progress(0)
                    status_text = st.empty()
                    update_results = []
                    rows = df_up.to_dict(orient='records')
                    
                    for i, row in enumerate(rows):
                        issue_key_raw = str(row.get(key_col, "")).strip()
                        if not issue_key_raw or issue_key_raw == "nan": continue
                        
                        # Trích xuất mã Key nếu nội dung là URL
                        extracted_keys = extract_issue_keys(issue_key_raw)
                        issue_key = extracted_keys[0] if extracted_keys else issue_key_raw
                        
                        try:
                            status_text.text(f"⏳ Đang cập nhật {issue_key} ({i+1}/{len(rows)})...")
                            update_jira_issue(issue_key, row)
                            update_results.append({"Key": issue_key, "Trạng thái": "Thành công ✅"})
                        except Exception as e:
                            update_results.append({"Key": issue_key, "Trạng thái": f"Lỗi ❌: {str(e)}"})
                        progress_bar.progress((i + 1) / len(rows))
                    
                    status_text.text("✅ Đã hoàn tất quá trình cập nhật hàng loạt!")
                    st.dataframe(pd.DataFrame(update_results), use_container_width=True)

with tab_manual:
    # Thêm bộ chọn để tách 2 mục
    manual_option = st.radio(
        "Chọn hình thức tạo:",
        ["Tạo 1 item thủ công", "Tạo nhiều item (Import file)"],
        horizontal=True
    )
    st.markdown("---")

    if manual_option == "Tạo 1 item thủ công":
        st.markdown("### 📝 Điền thông tin tạo 1 Test Item (dựa trên muc.txt)")
        
        with st.form("manual_create_form"):
            manual_data = {}
            mandatory_fields = [k for k in MUC_CONFIG.keys() if "*" in k]
            
            # Chia layout thành 2 cột cho form gọn hơn
            cols = st.columns(2)
            for i, (key, value) in enumerate(MUC_CONFIG.items()):
                target_col = cols[i % 2]
                
                # Xử lý các loại input dựa trên dữ liệu trong muc.txt
                if isinstance(value, list):
                    manual_data[key] = target_col.selectbox(key, options=value)
                elif value == "DATE_TYPE":
                    manual_data[key] = target_col.date_input(key).strftime("%Y-%m-%d")
                elif value == "" or isinstance(value, str):
                    if "Description" in key or "Comments" in key:
                        manual_data[key] = target_col.text_area(key, value if value != "DATE_TYPE" else "")
                    else:
                        manual_data[key] = target_col.text_input(key, value if value != "DATE_TYPE" else "")

            submitted = st.form_submit_button("🔨 Kiểm tra & Tạo JSON", type="primary")
            
            if submitted:
                # Kiểm tra các trường bắt buộc
                errors = []
                for mf in mandatory_fields:
                    if not manual_data.get(mf):
                        errors.append(f"Trường **{mf}** là bắt buộc.")
                
                if errors:
                    for err in errors: st.error(err)
                else:
                    with st.spinner("🚀 Đang đồng bộ hóa lên Jira..."):
                        try:
                            # Gọi hàm tạo Issue
                            result = create_jira_issue(manual_data)
                            issue_key = result.get("key")
                            issue_url = f"{JIRA_URL}/browse/{issue_key}"
                            
                            st.success(f"✅ Đã tạo Test Item thành công trên Jira!")
                            st.markdown(f"🔗 **Link Issue mới:** [{issue_url}]({issue_url})")
                            
                            # Hiển thị preview JSON
                            with st.expander("Xem chi tiết dữ liệu đã gửi"):
                                st.json(manual_data)
                            
                            st.session_state.manual_json = json.dumps(manual_data, indent=4, ensure_ascii=False)
                        except Exception as e:
                            st.error(str(e))

        if "manual_json" in st.session_state:
            st.download_button(
                label="📥 Tải về file JSON",
                data=st.session_state.manual_json,
                file_name=f"manual_test_item_{datetime.now().strftime('%Y%m%d')}.json",
                mime="application/json"
            )

    else:
        st.markdown("### 📁 Tạo nhiều Test Item (Import file JSON/Excel)")
        st.info("Chức năng này cho phép bạn upload file JSON hoặc Excel để kiểm tra tính hợp lệ và chuẩn hóa dữ liệu hàng loạt.")
        uploaded_file = st.file_uploader("Upload file dữ liệu (JSON hoặc Excel)", type=["json", "xlsx"], key="bulk_upload")
        
        if uploaded_file:
            try:
                # 1. Đọc dữ liệu từ file
                if uploaded_file.name.endswith(".json"):
                    data = json.load(uploaded_file)
                    if isinstance(data, dict): data = [data] # Chuyển về list nếu là single object
                    df_imported = pd.DataFrame(data)
                else:
                    df_imported = pd.read_excel(uploaded_file)

                # 2. Logic kiểm tra và chuẩn hóa
                errors = []
                validated_rows = []
                mandatory_fields = [k for k in MUC_CONFIG.keys() if "*" in k]
                
                for idx, row in df_imported.iterrows():
                    # Chuyển row thành dict và xóa khoảng trắng ở tên cột
                    row_data = {str(k).strip(): v for k, v in row.to_dict().items()}
                    # Tạo bản sao lowercase để tìm kiếm không phân biệt hoa thường
                    row_data_lower = {k.lower(): v for k, v in row_data.items()}
                    
                    # Kiểm tra cột STT. Nếu không có giá trị STT, bỏ qua không xử lý dòng này.
                    # Điều này giúp tránh báo lỗi thừa cho các dòng trống trong Excel.
                    stt_val = row_data_lower.get('stt')
                    if stt_val is None or pd.isna(stt_val) or str(stt_val).strip() == "":
                        continue
                        
                    row_errors = []
                    clean_row = {}
                    
                    for config_key, config_val in MUC_CONFIG.items():
                        clean_key = config_key.replace("*", "").strip()
                        
                        # 1. Tìm giá trị: Ưu tiên cột chính xác (có dấu *) -> Cột không dấu *
                        val = row_data.get(config_key)
                        if val is None or pd.isna(val) or str(val).strip() == "":
                            val = row_data.get(clean_key)
                        
                        # Thử tìm kiếm không phân biệt hoa thường nếu vẫn chưa thấy
                        if val is None or pd.isna(val) or str(val).strip() == "":
                            val = row_data_lower.get(clean_key.lower())
                        
                        # 2. Nếu là Summary và đang trống, ánh xạ từ cột "Test Item" (không phân biệt hoa thường)
                        if (val is None or pd.isna(val) or str(val).strip() == "") and clean_key.lower() == "summary":
                            for col_name in row_data.keys():
                                if col_name.lower() == "test item":
                                    val = row_data.get(col_name)
                                    break

                        # 3. Nếu vẫn không có giá trị, lấy giá trị mặc định từ MUC_CONFIG (ví dụ Project, Issue Type)
                        if (val is None or pd.isna(val) or str(val).strip() == ""):
                            if isinstance(config_val, str) and config_val not in ["", "DATE_TYPE"]:
                                val = config_val

                        # 4. Kiểm tra trường bắt buộc
                        if config_key in mandatory_fields and (val is None or pd.isna(val) or str(val).strip() == ""):
                            row_errors.append(f"Thiếu trường '{clean_key}'")
                        
                        # Chuẩn hóa định dạng ngày
                        if config_val == "DATE_TYPE" and val and not pd.isna(val) and str(val).strip() != "":
                            try:
                                val = pd.to_datetime(val).strftime("%Y-%m-%d")
                            except:
                                row_errors.append(f"Sai định dạng ngày tại '{config_key}' ({val})")
                        
                        clean_row[config_key] = val if not pd.isna(val) else ""
                    
                    if row_errors:
                        errors.append(f"Dòng {idx + 1}: " + ", ".join(row_errors))
                    validated_rows.append(clean_row)

                # 3. Hiển thị kết quả kiểm tra
                if errors:
                    st.error("❌ Phát hiện lỗi dữ liệu. Vui lòng sửa lại file và import lại:")
                    for err in errors[:15]: st.write(f"- {err}")
                    if len(errors) > 15: st.write(f"... và {len(errors)-15} lỗi khác.")
                else:
                    st.success(f"✅ Dữ liệu hợp lệ! Đã chuẩn hóa {len(validated_rows)} dòng.")
                    final_df = pd.DataFrame(validated_rows)
                    # Cho phép sửa dữ liệu trước khi bấm nút tạo hàng loạt
                    final_df = st.data_editor(final_df, use_container_width=True, num_rows="dynamic", key="editor_bulk")

                    if st.button("🚀 Bắt đầu tạo Issue trên Jira hàng loạt", type="primary", key="btn_bulk_create"):
                        results = []
                        rows_to_process = final_df.to_dict(orient='records')
                        progress_bar = st.progress(0)
                        status_text = st.empty()
                        
                        for i, row in enumerate(rows_to_process):
                            # Lấy tên Test Item từ Summary để hiển thị và lưu file kết quả
                            test_item_val = row.get("Summary*") or row.get("Summary") or row.get("Test Item") or ""
                            
                            try:
                                status_text.text(f"⏳ Đang tạo item {i+1}/{len(rows_to_process)}: {test_item_val}")
                                # Gọi hàm tạo issue cho từng dòng
                                jira_res = create_jira_issue(row)
                                key = jira_res.get('key')
                                url = f"{JIRA_URL}/browse/{key}"
                                results.append({
                                    "STT": i + 1,
                                    "Test Item": test_item_val,
                                    "Jira Link": url
                                })
                            except Exception as e:
                                results.append({
                                    "STT": i + 1,
                                    "Test Item": test_item_val,
                                    "Jira Link": f"Lỗi: {str(e)}"
                                })
                            progress_bar.progress((i + 1) / len(rows_to_process))
                        
                        status_text.text("✅ Quá trình tạo Issue hoàn tất!")
                        res_df = pd.DataFrame(results)
                        st.markdown("### 📋 Danh sách Issue đã tạo")
                        st.dataframe(res_df, use_container_width=True)
                        
                        # Xuất file Excel kết quả (Test Item & Link)
                        output = io.BytesIO()
                        with pd.ExcelWriter(output, engine='openpyxl') as writer:
                            res_df.to_excel(writer, index=False, sheet_name='Created Issues')
                        
                        st.download_button(
                            label="📥 Tải kết quả (Test Item & Link)",
                            data=output.getvalue(),
                            file_name=f"jira_bulk_results_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            use_container_width=True
                        )
            except Exception as e:
                st.error(f"Lỗi khi xử lý file: {e}")

with tab_delete:
    st.markdown("### 🗑️ Xóa Test Item trên Jira")
    st.warning("⚠️ **Chú ý:** Hành động xóa Issue là vĩnh viễn và không thể khôi phục. Vui lòng kiểm tra kỹ mã Issue trước khi thực hiện.")
    
    delete_input = st.text_area("Nhập Mã hoặc Link Issue cần xóa", 
                                placeholder="Dán link Jira hoặc mã Issue tại đây, mỗi mã 1 dòng...\nVí dụ: EMT-12345", 
                                height=150, 
                                key="delete_jira_input")
    
    confirm_delete = st.checkbox("Tôi xác nhận muốn xóa vĩnh viễn các Issue trên", key="confirm_del_cb")
    
    if st.button("🔥 Thực hiện xóa vĩnh viễn", type="primary", disabled=not confirm_delete):
        keys_to_delete = extract_issue_keys(delete_input)
        
        if not keys_to_delete:
            st.error("❌ Không tìm thấy mã Issue nào hợp lệ trong nội dung bạn nhập.")
        else:
            progress_bar = st.progress(0)
            status_text = st.empty()
            delete_results = []
            
            for i, key in enumerate(keys_to_delete):
                try:
                    status_text.text(f"⏳ Đang xóa {key} ({i+1}/{len(keys_to_delete)})...")
                    delete_jira_issue(key)
                    delete_results.append({"Key": key, "Trạng thái": "Thành công ✅", "Chi tiết": "Đã xóa vĩnh viễn"})
                except Exception as e:
                    delete_results.append({"Key": key, "Trạng thái": "Lỗi ❌", "Chi tiết": str(e)})
                progress_bar.progress((i + 1) / len(keys_to_delete))
            
            status_text.text("✅ Quá trình xóa hoàn tất!")
            st.markdown("#### Kết quả xử lý:")
            st.dataframe(pd.DataFrame(delete_results), use_container_width=True)

st.caption("Powered by Jira Server API")