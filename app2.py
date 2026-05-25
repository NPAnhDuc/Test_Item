import streamlit as st
import pandas as pd
import google.generativeai as genai
import json
import os
import requests
import re
import io
from requests.auth import HTTPBasicAuth
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# ====================== CONFIG ======================
st.set_page_config(
    page_title="QCD_tool",
    page_icon="🛠️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ====================== CUSTOM CSS ======================
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap');
    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
    .main { background-color: #f1f5f9; }
    .main-header { font-size: 30px; font-weight: 700; color: #0f172a; margin-bottom: 8px; letter-spacing: -1px; }
    .sub-header { font-size: 15px; color: #475569; margin-bottom: 32px; }
    .stButton>button { width: 100%; height: 48px; font-size: 16px; font-weight: 600; background: #0369a1; color: white; border: none; border-radius: 6px; transition: all 0.3s ease; }
    .stButton>button:hover { background: #075985; box-shadow: 0 4px 10px rgba(3, 105, 161, 0.3); }
    .metric-card { background: white; padding: 18px; border-radius: 10px; text-align: center; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1); border-left: 5px solid #0369a1; }
    .metric-num { font-size: 26px; font-weight: 700; color: #0f172a; margin: 0; }
    .metric-label { font-size: 12px; color: #64748b; font-weight: 600; text-transform: uppercase; margin-bottom: 2px; }
    [data-testid="stDataFrame"] { background-color: white; padding: 10px; border-radius: 10px; border: 1px solid #e2e8f0; }
    [data-testid="stSidebar"] { background-color: #0f172a; }
    [data-testid="stSidebar"] .stMarkdown p, [data-testid="stSidebar"] h2 { color: #f1f5f9 !important; }
    .stAlert { border-radius: 8px; border: none; }
    .jira-badge { background: #0052cc; color: white; padding: 3px 10px; border-radius: 12px; font-size: 12px; font-weight: 600; }
</style>
""", unsafe_allow_html=True)

st.markdown('<h1 class="main-header">️ QCD_tool — Quản Lý Chất Lượng Hệ Thống</h1>', unsafe_allow_html=True)
st.markdown('<p class="sub-header">Jira Integration • AI-Powered Testing • Smart Analysis</p>', unsafe_allow_html=True)

# ====================== GEMINI SETUP ======================
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel('gemini-2.5-flash', generation_config={"temperature": 0})

# ====================== JIRA CONFIG ======================
JIRA_URL      = os.getenv("JIRA_URL", "").rstrip("/")
JIRA_USERNAME = os.getenv("JIRA_USERNAME", "")
JIRA_TOKEN    = os.getenv("JIRA_API_TOKEN", "")
JIRA_PROJECT  = os.getenv("JIRA_PROJECT_KEY", "")

JIRA_HEADERS = {
    "Authorization": f"Bearer {JIRA_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# ====================== SETUP SESSION VỚI RETRY ======================
def create_jira_session():
    session = requests.Session()
    retries = Retry(total=5, backoff_factor=1, status_forcelist=[500, 502, 503, 504], raise_on_status=False)
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(JIRA_HEADERS)
    return session

jira_session = create_jira_session()

# ====================== PATH CONFIG ======================
TEMPLATE_PATH = r"D:\Vinfast\create_testitem\Data\Test_Data_Structure_V3.xlsx"
TRAIN_DATA_PATH = r"D:\Vinfast\create_testitem\Data\Data_train.xlsx"
MUC_TXT_PATH = r"D:\Vinfast\create_testitem\Data\test\muc.txt"

# ====================== HÀM HỖ TRỢ (Từ testitem.py) ======================
def parse_muc_config(file_path):
    """Đọc file muc.txt và chuyển thành dictionary các options."""
    config = {}
    if not os.path.exists(file_path): return config
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        matches = re.findall(r'([^=\n]+)\s*=\s*"(.*?)"', content, re.DOTALL)
        for key, value in matches:
            key = key.strip()
            lines = [l.strip() for l in value.split('\n') if l.strip()]
            if not lines: config[key] = ""
            elif len(lines) == 1 and "Date" not in lines[0]: config[key] = lines[0]
            elif "Date" in lines[0]: config[key] = "DATE_TYPE"
            else: config[key] = lines
        return config
    except Exception as e:
        st.error(f"Lỗi đọc file muc.txt: {e}")
        return {}

MUC_CONFIG = parse_muc_config(MUC_TXT_PATH)

def get_template_headers():
    """Lấy danh sách các cột từ file template Excel."""
    default_headers = [
        "Project", "Test Item", "Description", "PIC", "Label", "MasterTest", "Department", 
        "Category", "Domain", "Original FIP", "Total TCs", "Apply Test", 
        "Current FIP", "Other Ref"
    ]
    if os.path.exists(TEMPLATE_PATH):
        try:
            df_temp = pd.read_excel(TEMPLATE_PATH, nrows=0)
            if not df_temp.columns.empty:
                return list(df_temp.columns)
        except Exception as e:
            st.warning(f"⚠️ Không thể đọc header từ template: {e}. Sử dụng cột mặc định.")
    return default_headers

def extract_issue_keys(input_str: str) -> list:
    return list(dict.fromkeys(re.findall(r'([A-Z][A-Z0-9]+-[0-9]+)', input_str)))

def fetch_single_jira_issue(issue_key: str):
    url = f"{JIRA_URL}/rest/api/2/issue/{issue_key}"
    resp = jira_session.get(url, verify=False, timeout=30)
    if resp.status_code == 200: return resp.json()
    elif resp.status_code == 404: raise Exception(f"❌ Không tìm thấy Issue: {issue_key}")
    raise Exception(f"❌ Lỗi Jira API {resp.status_code}: {resp.text[:200]}")

def get_jira_field_metadata():
    try:
        resp = jira_session.get(f"{JIRA_URL}/rest/api/2/field", verify=False, timeout=20)
        if resp.status_code == 200:
            return {f["name"].lower(): {"id": f["id"], "type": f.get("schema", {}).get("type", "string")} for f in resp.json()}
    except: pass
    return {}

def get_jira_all_fields():
    try:
        resp = jira_session.get(f"{JIRA_URL}/rest/api/2/field", verify=False, timeout=20)
        if resp.status_code == 200:
            return [{"id": f["id"], "name": f["name"]} for f in resp.json()]
    except: pass
    return []

def build_jira_payload(manual_data: dict, field_meta: dict):
    fields_payload = {}
    system_map = {
        "summary": "summary", "test item": "summary", "description": "description", 
        "priority": "priority", "labels": "labels", "assignee": "assignee", 
        "pic": "assignee", "project": "project", "issue type": "issuetype",
        "security level": "security", "resolution": "resolution"
    }
    for config_key, val in manual_data.items():
        val_str_raw = str(val).strip()
        if not val_str_raw or val_str_raw.lower() in ["nan", "none", "null"]: continue
        
        clean_key = config_key.replace("*", "").strip().lower()
        field_info = field_meta.get(clean_key)
        target_id = system_map.get(clean_key) or (field_info["id"] if field_info else None)
        
        if not target_id: continue
        
        field_type = field_info["type"] if field_info else "string"
        if target_id in ["summary", "description"]: fields_payload[target_id] = str(val)
        elif target_id in ["priority", "security", "resolution", "issuetype"]: fields_payload[target_id] = {"name": str(val)}
        elif target_id == "assignee": fields_payload[target_id] = {"name": str(val)}
        elif target_id == "project":
            val_str = str(val)
            project_key = val_str.split("(")[1].split(")")[0] if "(" in val_str else val_str
            fields_payload["project"] = {"key": project_key}
        elif target_id == "labels": fields_payload[target_id] = [l.strip() for l in str(val).replace(",", " ").split() if l.strip()]
        elif field_type == "number":
            try: fields_payload[target_id] = float(str(val).replace(',', '').strip())
            except: pass
        elif field_type == "option": fields_payload[target_id] = {"value": str(val)}
        elif field_type == "array": fields_payload[target_id] = [str(val)]
        elif field_type == "user": fields_payload[target_id] = {"name": str(val)}
        else: fields_payload[target_id] = str(val)
    return fields_payload

def create_jira_issue(manual_data: dict):
    field_meta = get_jira_field_metadata()
    fields = build_jira_payload(manual_data, field_meta)
    if "project" not in fields: fields["project"] = {"key": "EMT"}
    if "issuetype" not in fields: fields["issuetype"] = {"name": "Test Item"}
    resp = jira_session.post(f"{JIRA_URL}/rest/api/2/issue", json={"fields": fields}, verify=False, timeout=30)
    if resp.status_code == 201: return resp.json()
    raise Exception(f"❌ Lỗi tạo Jira: {resp.status_code} - {resp.text}")

def update_jira_issue(issue_key: str, manual_data: dict):
    field_meta = get_jira_field_metadata()
    payload = {"fields": build_jira_payload(manual_data, field_meta)}
    resp = jira_session.put(f"{JIRA_URL}/rest/api/2/issue/{issue_key}", json=payload, verify=False, timeout=30)
    if resp.status_code == 204: return True
    raise Exception(f"❌ Lỗi cập nhật Jira: {resp.status_code} - {resp.text}")

def delete_jira_issue(issue_key: str):
    resp = jira_session.delete(f"{JIRA_URL}/rest/api/2/issue/{issue_key}", verify=False, timeout=30)
    if resp.status_code == 204: return True
    raise Exception(f"❌ Lỗi xóa Jira: {resp.status_code} - {resp.text}")

def process_jira_with_ai(jira_issues: list, columns: list):
    try:
        dept_file_path = r"D:\Vinfast\create_testitem\Data\mục\Source of Issue.txt"
        valid_departments = []
        if os.path.exists(dept_file_path):
            with open(dept_file_path, "r", encoding="utf-8") as f:
                valid_departments = [line.strip() for line in f.readlines() if line.strip() and line.strip() != "None"]

        prompt = f"""
        Bạn là chuyên gia phân tích dữ liệu kiểm thử. Nhiệm vụ của bạn là quét phần 'Description' của Jira Issues để trích xuất các dòng Test Item hoặc Bug Fix quan trọng.
        QUY TẮC LỌC DỮ LIỆU:
        - Nhận diện các dòng mô tả Test Item thường kết thúc bằng mã Jira (LIMO-20957, CCB-22466...).
        - Điền thông tin vào các cột: {columns}.
        - Cột 'Department': Chọn từ: {valid_departments}.
        - Trả về JSON list.
        DỮ LIỆU JIRA: {json.dumps(jira_issues, ensure_ascii=False)}
        """
        response = model.generate_content(prompt)
        text = response.text.strip()
        if "```json" in text: text = text.split("```json")[1].split("```")[0].strip()
        return json.loads(text)
    except: return []

# ====================== HÀM LẤY DATA TỪ JIRA ======================
def fetch_jira_issues(jql: str, max_results: int = 500) -> pd.DataFrame:
    """
    Gọi Jira REST API, lấy tất cả issues theo JQL (có phân trang).
    Trả về DataFrame với cột: Key, Summary, Description, Markets, Status, IssueType
    """
    all_issues = []
    start_at   = 0
    page_size  = 100  # Jira Server tối đa 100/request

    while True:
        url = f"{JIRA_URL}/rest/api/2/search"
        params = {
            "jql":        jql,
            "startAt":    start_at,
            "maxResults": page_size,
            # Chỉ lấy các field cần thiết → nhanh hơn
            "fields":     "key,summary,description,status,issuetype,customfield_10000"
            #                                                          ↑ thay bằng field Markets thực tế nếu có
        }

        resp = requests.get(url, params=params, headers=JIRA_HEADERS, verify=False, timeout=30)

        if resp.status_code == 401:
            raise Exception("❌ Sai username/token Jira. Kiểm tra lại .env")
        if resp.status_code == 400:
            raise Exception(f"❌ JQL không hợp lệ: {resp.json().get('errorMessages', '')}")
        if resp.status_code != 200:
            raise Exception(f"❌ Jira API lỗi {resp.status_code}: {resp.text[:200]}")

        data       = resp.json()
        issues     = data.get("issues", [])
        all_issues.extend(issues)

        # Kiểm tra còn trang tiếp không
        total    = data.get("total", 0)
        start_at += len(issues)
        if start_at >= total or not issues:
            break

    # ── Parse sang DataFrame ──
    rows = []
    for issue in all_issues:
        fields = issue.get("fields", {})

        # Description có thể là None
        desc = fields.get("description") or ""

        # Markets: nếu dùng custom field thì đổi tên field ở đây
        markets = fields.get("customfield_10000") or ""
        if isinstance(markets, dict):   # Một số field trả về object
            markets = markets.get("value", "")
        if isinstance(markets, list):   # Một số field multi-select trả về list
            markets = ", ".join([m.get("value", str(m)) for m in markets])

        rows.append({
            "Key":         issue.get("key", ""),
            "Summary":     fields.get("summary", "") or "",
            "Description": desc,
            "Markets":     str(markets),
            "Status":      fields.get("status", {}).get("name", "") or "",
            "IssueType":   fields.get("issuetype", {}).get("name", "") or "",
        })

    return pd.DataFrame(rows)


def test_jira_connection() -> bool:
    """Ping Jira để kiểm tra kết nối."""
    try:
        url  = f"{JIRA_URL}/rest/api/2/myself"
        resp = requests.get(url, headers=JIRA_HEADERS, verify=False, timeout=10)
        return resp.status_code == 200
    except Exception:
        return False


# ====================== SIDEBAR ======================
st.sidebar.header("⚙️ Cấu hình")

menu = st.sidebar.selectbox("🚀 Chọn chức năng", ["So sánh tương đồng", "Tạo Test Item"])

jql_input = f'project = "{JIRA_PROJECT}" ORDER BY created DESC'

st.sidebar.markdown("---")

if menu == "Tạo Test Item":
    st.sidebar.markdown("🔍 **Công cụ tìm Field ID**")
    if st.sidebar.button("📋 Liệt kê tất cả Jira Fields"):
        fields_list = get_jira_all_fields()
        if fields_list:
            st.sidebar.write("ID hỗ trợ cấu hình:")
            st.sidebar.dataframe(pd.DataFrame(fields_list), height=200)
    st.sidebar.markdown("---")

if menu == "So sánh tương đồng":
    # -- Excel section --
    st.sidebar.markdown("### 📤 NEW LIST (Excel/CSV)")
    new_file = st.sidebar.file_uploader(
        "Upload file kế hoạch mới",
        type=["xlsx", "xls", "csv"],
        help="File Excel chứa các kế hoạch kiểm thử mới cần so sánh"
    )
    st.sidebar.markdown("---")
    # -- Threshold --
    threshold = st.sidebar.slider("Ngưỡng tương đồng (%)", min_value=40, max_value=90, value=50, step=5)

# ====================== MAIN BUTTON ======================
run_btn = False
if menu == "So sánh tương đồng":
    run_btn = st.sidebar.button(f"🚀 Chạy {menu}", type="primary")

# ====================== MAIN LOGIC ======================
if run_btn and menu == "So sánh tương đồng":
    if not new_file:
        st.error("❌ Vui lòng upload file New List!")
    elif not JIRA_URL or not JIRA_USERNAME or not JIRA_TOKEN:
        st.error("❌ Chưa cấu hình Jira trong file .env (JIRA_URL, JIRA_USERNAME, JIRA_API_TOKEN)")
    else:
        with st.spinner("⏳ Đang kết nối Jira và đọc dữ liệu..."):
            try:
                # ── 1. Lấy Master List từ Jira ──
                st.info(f"🔵 Đang tải issues từ Jira: `{jql_input}`")
                master_df = fetch_jira_issues(jql_input, max_results=1000)

                if master_df.empty:
                    st.warning("⚠️ Jira không trả về issue nào với JQL trên. Kiểm tra lại JQL.")
                    st.stop()

                # ── 2. Đọc New List từ Excel ──
                def read_file(file):
                    if file.name.endswith('.csv'):
                        return pd.read_csv(file)
                    return pd.read_excel(file)

                new_df = read_file(new_file)

                st.success(
                    f"✅ Tải xong! "
                    f"Jira (Master): **{len(master_df)}** issues | "
                    f"Excel (New): **{len(new_df)}** dòng"
                )

                # Preview
                with st.expander("📋 Xem cấu trúc dữ liệu"):
                    c1, c2 = st.columns(2)
                    with c1:
                        st.markdown("**🔵 Master (Jira)**")
                        st.dataframe(master_df.head(3), use_container_width=True)
                    with c2:
                        st.markdown("**🟢 New (Excel)**")
                        st.dataframe(new_df.head(3), use_container_width=True)

            except Exception as e:
                st.error(f"❌ Lỗi khi lấy dữ liệu: {str(e)}")
                st.stop()

        with st.spinner("🤖 Đang phân tích bằng Gemini AI..."):
            try:
                # ── 3. Chuẩn bị data gửi cho Gemini ──
                s1 = master_df[['Description', 'Summary', 'Markets']].fillna('').to_dict(orient='records')
                s2 = new_df[['Description', 'Summary', 'Markets']].fillna('').to_dict(orient='records')

                # ── 4. Prompt ──
                prompt = f"""Bạn là chuyên gia phân tích kế hoạch kiểm thử phần mềm.
So sánh từng kế hoạch trong NEW LIST với MASTER LIST.
Chỉ dựa trên 3 trường: Description (50%), Summary (30%), Markets (20%).

MASTER LIST ({len(s1)} items - lấy từ Jira):
{json.dumps(s1, ensure_ascii=False)[:20000]}

NEW LIST ({len(s2)} items - từ Excel):
{json.dumps(s2, ensure_ascii=False)[:20000]}

Trả về **chỉ JSON thuần**, không markdown:
[
  {{"new_id": index, "master_id": index, "similarity_score": 0-100,
    "similarity_level": "DUPLICATE" hoặc "SIMILAR",
    "matched_fields": ["Description", ...], "reason": "lý do ngắn gọn"}}
]
Chỉ trả về các cặp >= {threshold}%"""

                response = model.generate_content(prompt)
                text     = response.text.strip()

                # ── 5. Parse JSON ──
                if "```json" in text:
                    text = text.split("```json")[1].split("```")[0].strip()
                elif "```" in text:
                    text = text.split("```")[1].strip()

                matches = json.loads(text) if text else []
                matches = [
                    m for m in matches
                    if isinstance(m.get('similarity_score'), (int, float))
                    and m['similarity_score'] >= threshold
                ]

                if not matches:
                    st.info("ℹ️ Không tìm thấy cặp tương đồng nào với ngưỡng hiện tại.")
                else:
                    # ── 6. Build result DataFrame ──
                    detail_rows = []
                    for m in matches:
                        ni = int(m.get('new_id', -1))
                        mi = int(m.get('master_id', -1))
                        if ni < 0 or mi < 0:
                            continue

                        s2r = new_df.iloc[ni]    if ni < len(new_df)    else {}
                        s1r = master_df.iloc[mi] if mi < len(master_df) else {}

                        detail_rows.append({
                            "NEW_Row":          ni + 1,
                            "NEW_Key":          str(s2r.get('Key', ''))[:50],
                            "NEW_Summary":      str(s2r.get('Summary', ''))[:300],
                            "NEW_Description":  str(s2r.get('Description', ''))[:300],
                            "NEW_Markets":      str(s2r.get('Markets', ''))[:150],
                            # Master từ Jira → có Key thật
                            "MASTER_JiraKey":   str(s1r.get('Key', ''))[:50],
                            "MASTER_Summary":   str(s1r.get('Summary', ''))[:300],
                            "MASTER_Description": str(s1r.get('Description', ''))[:300],
                            "MASTER_Markets":   str(s1r.get('Markets', ''))[:150],
                            "MASTER_Status":    str(s1r.get('Status', '')),
                            "Similarity_Score": int(m.get('similarity_score', 0)),
                            "Similarity_Level": m.get('similarity_level', 'SIMILAR'),
                            "Matched_Fields":   ', '.join(m.get('matched_fields', []))
                                                if isinstance(m.get('matched_fields'), list)
                                                else str(m.get('matched_fields', '')),
                            "Reason":           str(m.get('reason', ''))[:200],
                            # Link trực tiếp đến issue Jira
                            "Jira_Link":        f"{JIRA_URL}/browse/{s1r.get('Key', '')}"
                                                if s1r.get('Key') else "",
                        })

                    result_df = pd.DataFrame(detail_rows)

                    # ── 7. Stats ──
                    dup      = len([r for r in detail_rows if r['Similarity_Score'] >= 70])
                    sim      = len(detail_rows) - dup
                    no_match = len(new_df) - len(set(r['NEW_Row'] - 1 for r in detail_rows))

                    st.markdown("### 📊 Kết quả phân tích")

                    def render_card(label, value, color="#0369a1"):
                        return f"""
                        <div class="metric-card" style="border-left-color: {color}">
                            <div class="metric-label">{label}</div>
                            <div class="metric-num" style="color: {color}">{value}</div>
                        </div>"""

                    cols = st.columns(5)
                    cols[0].markdown(render_card("Jira Issues",  len(master_df), "#0052cc"), unsafe_allow_html=True)
                    cols[1].markdown(render_card("New List",     len(new_df),    "#0369a1"), unsafe_allow_html=True)
                    cols[2].markdown(render_card("Trùng lặp",   dup,            "#dc2626"), unsafe_allow_html=True)
                    cols[3].markdown(render_card("Tương đồng",  sim,            "#d97706"), unsafe_allow_html=True)
                    cols[4].markdown(render_card("Duy nhất",    no_match,       "#059669"), unsafe_allow_html=True)

                    st.write("")
                    st.dataframe(result_df, use_container_width=True, height=500)

                    # ── 8. Download ──
                    csv = result_df.to_csv(index=False).encode('utf-8')
                    st.download_button(
                        label="📥 Tải kết quả CSV",
                        data=csv,
                        file_name=f"ket_qua_so_sanh_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
                        mime="text/csv"
                    )

            except json.JSONDecodeError:
                st.error("❌ Gemini trả về JSON không hợp lệ. Thử lại hoặc giảm số lượng issues.")
                st.code(text[:500])
            except Exception as e:
                st.error(f"❌ Lỗi phân tích: {str(e)}")
                st.code(str(e))

elif menu == "Tạo Test Item":
    tab_extract, tab_update, tab_manual, tab_delete = st.tabs(["🔍 Trích xuất từ Jira", "🔧 Cập nhật Test Item", "📝 Tạo thủ công (muc.txt)", "🗑️ Xóa Test Item"])

    with tab_extract:
        st.markdown("Dán đường link Jira để lấy thông tin và định dạng thành bảng.")
        jira_input = st.text_area("Jira Issue Links hoặc Keys", placeholder="VFM-591822", height=150)
        include_subtasks = st.checkbox("Tự động lấy Sub-tasks", value=True)

        if st.button("🚀 Trích xuất dữ liệu", type="primary"):
            input_keys = extract_issue_keys(jira_input)
            if not input_keys: st.error("❌ Không tìm thấy mã Issue nào hợp lệ.")
            else:
                jira_data_to_ai = []
                processed_keys = set()
                headers = get_template_headers()
                with st.spinner(f"⏳ Đang xử lý {len(input_keys)} Issue..."):
                    try:
                        for key in input_keys:
                            if key in processed_keys: continue
                            main_issue = fetch_single_jira_issue(key)
                            issues_to_process = [main_issue]
                            if include_subtasks:
                                for stak in main_issue.get("fields", {}).get("subtasks", []):
                                    issues_to_process.append(fetch_single_jira_issue(stak['key']))
                            for iss in issues_to_process:
                                if iss.get("key") not in processed_keys:
                                    jira_data_to_ai.append({"key": iss.get("key"), "summary": iss.get("fields", {}).get("summary", ""), "description": iss.get("fields", {}).get("description", "")})
                                    processed_keys.add(iss.get("key"))
                        final_results = process_jira_with_ai(jira_data_to_ai, headers)
                        st.session_state.extracted_df = pd.DataFrame(final_results)
                        st.session_state.orig_keys_count = len(input_keys)
                    except Exception as e: st.error(str(e))

        if "extracted_df" in st.session_state:
            output_df = st.data_editor(st.session_state.extracted_df, use_container_width=True, num_rows="dynamic")
            col_web, col_local = st.columns(2)
            with col_web:
                buffer = io.BytesIO()
                output_df.to_excel(buffer, index=False)
                st.download_button("📥 Tải file Excel", buffer.getvalue(), "jira_data.xlsx", use_container_width=True)
            with col_local:
                if st.button("💾 Cập nhật Data_train.xlsx", type="primary", use_container_width=True):
                    try:
                        old_df = pd.read_excel(TRAIN_DATA_PATH) if os.path.exists(TRAIN_DATA_PATH) else pd.DataFrame()
                        pd.concat([old_df, output_df], ignore_index=True).to_excel(TRAIN_DATA_PATH, index=False)
                        st.success("✅ Đã lưu thành công!")
                    except: st.error("❌ Lỗi: Hãy đóng file Data_train.xlsx trước.")

    with tab_update:
        update_mode = st.radio("Chế độ cập nhật:", ["Cập nhật 1 item", "Cập nhật hàng loạt (Bulk Update)"], horizontal=True)
        if update_mode == "Cập nhật 1 item":
            col_in, col_btn = st.columns([4, 1])
            update_input = col_in.text_input("Mã hoặc Link Issue Jira", placeholder="EMT-123")
            if col_btn.button("🔍 Load Thông tin", use_container_width=True) and update_input:
                keys = extract_issue_keys(update_input)
                if keys:
                    try: st.session_state.u_data = fetch_single_jira_issue(keys[0]); st.session_state.u_key = keys[0]
                    except Exception as e: st.error(str(e))
            if "u_data" in st.session_state:
                with st.form("u_form"):
                    u_manual = {}; cols = st.columns(2); f = st.session_state.u_data.get("fields", {})
                    for i, (k, v) in enumerate(MUC_CONFIG.items()):
                        clean = k.replace("*","").lower(); cur = f.get(clean, "") if clean in ["summary","description"] else ""
                        if isinstance(v, list): u_manual[k] = cols[i%2].selectbox(k, v, index=v.index(cur) if cur in v else 0)
                        elif v == "DATE_TYPE": u_manual[k] = cols[i%2].date_input(k).strftime("%Y-%m-%d")
                        else: u_manual[k] = cols[i%2].text_input(k, cur)
                    if st.form_submit_button("🚀 Cập nhật Jira", type="primary"):
                        try: update_jira_issue(st.session_state.u_key, u_manual); st.success("✅ Thành công!")
                        except Exception as e: st.error(str(e))
        else:
            u_file = st.file_uploader("Chọn file Excel để cập nhật", type=["xlsx"])
            if u_file:
                df_up = pd.read_excel(u_file)
                k_col = next((c for c in df_up.columns if str(c).lower() in ['key', 'issue key']), None)
                if k_col:
                    df_up = st.data_editor(df_up, use_container_width=True)
                    if st.button("🚀 Bắt đầu cập nhật hàng loạt", type="primary"):
                        prog = st.progress(0); rows = df_up.to_dict('records')
                        for i, r in enumerate(rows):
                            key = extract_issue_keys(str(r.get(k_col,"")))[0]
                            try: update_jira_issue(key, r)
                            except: pass
                            prog.progress((i+1)/len(rows))
                        st.success("✅ Hoàn tất!")

    with tab_manual:
        manual_option = st.radio("Chọn hình thức tạo:", ["Tạo 1 item thủ công", "Tạo nhiều item (Import file)"], horizontal=True)
        if manual_option == "Tạo 1 item thủ công":
            with st.form("m_form"):
                m_data = {}; cols = st.columns(2)
                for i, (k, v) in enumerate(MUC_CONFIG.items()):
                    if isinstance(v, list): m_data[k] = cols[i%2].selectbox(k, v)
                    elif v == "DATE_TYPE": m_data[k] = cols[i%2].date_input(k).strftime("%Y-%m-%d")
                    else: m_data[k] = cols[i%2].text_input(k)
                if st.form_submit_button("🔨 Tạo Issue", type="primary"):
                    try: res = create_jira_issue(m_data); st.success(f"✅ Đã tạo: {res['key']}")
                    except Exception as e: st.error(str(e))
        else:
            bulk_f = st.file_uploader("Upload file dữ liệu (JSON/Excel)", type=["json", "xlsx"])
            if bulk_f:
                df_b = pd.read_excel(bulk_f) if bulk_f.name.endswith('xlsx') else pd.DataFrame(json.load(bulk_f))
                # Logic chuẩn hóa dữ liệu từ MUC_CONFIG (như bên testitem.py)
                mandatory = [k for k in MUC_CONFIG.keys() if "*" in k]
                validated = []
                for idx, row in df_b.iterrows():
                    row_d = {str(k).strip(): v for k, v in row.to_dict().items()}
                    clean_row = {}
                    for ck, cv in MUC_CONFIG.items():
                        val = row_d.get(ck) or row_d.get(ck.replace("*",""))
                        if (val is None or pd.isna(val)) and isinstance(cv, str) and cv not in ["","DATE_TYPE"]: val = cv
                        clean_row[ck] = val if not pd.isna(val) else ""
                    validated.append(clean_row)
                final_df = st.data_editor(pd.DataFrame(validated), use_container_width=True)
                if st.button("🚀 Bắt đầu tạo Issue hàng loạt", type="primary"):
                    prog = st.progress(0); status = st.empty(); results = []
                    rows = final_df.to_dict('records')
                    for i, r in enumerate(rows):
                        sum_val = r.get("Summary*") or r.get("Summary") or ""
                        status.text(f"⏳ Đang tạo: {sum_val}")
                        try:
                            res = create_jira_issue(r)
                            results.append({"STT": i+1, "Item": sum_val, "Link": f"{JIRA_URL}/browse/{res['key']}"})
                        except Exception as e:
                            results.append({"STT": i+1, "Item": sum_val, "Link": f"Lỗi: {str(e)}"})
                        prog.progress((i+1)/len(rows))
                    st.dataframe(pd.DataFrame(results), use_container_width=True)

    with tab_delete:
        st.markdown("### 🗑️ Xóa Test Item")
        d_input = st.text_area("Mã hoặc Link Issue cần xóa", height=150)
        confirm = st.checkbox("Tôi xác nhận muốn xóa vĩnh viễn")
        if st.button("🔥 Thực hiện xóa", type="primary", disabled=not confirm):
            keys = extract_issue_keys(d_input)
            if not keys: st.error("❌ Không tìm thấy mã Issue.")
            else:
                prog = st.progress(0)
                for i, k in enumerate(keys):
                    try: delete_jira_issue(k)
                    except: pass
                    prog.progress((i+1)/len(keys))
                st.success("✅ Đã hoàn thành lệnh xóa!")

else:
    if menu == "So sánh tương đồng":
        st.info("👈 Upload file Excel rồi nhấn **Chạy Phân Tích**")