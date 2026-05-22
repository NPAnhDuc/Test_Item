import streamlit as st
import pandas as pd
import google.generativeai as genai
import json
import os
import requests
from requests.auth import HTTPBasicAuth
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
st.sidebar.markdown("---")

# -- Jira section --
st.sidebar.markdown("### 🔵 MASTER LIST (từ Jira)")

# JQL mặc định: lấy toàn bộ issues của project
default_jql = f'project = "{JIRA_PROJECT}" ORDER BY created DESC'
jql_input = st.sidebar.text_area(
    "JQL Query",
    value=default_jql,
    height=80,
    help='Ví dụ: project = "VF6" AND issuetype = "Test" ORDER BY created DESC'
)

# Nút test kết nối
if st.sidebar.button("🔌 Test kết nối Jira"):
    if test_jira_connection():
        st.sidebar.success("✅ Kết nối Jira thành công!")
    else:
        st.sidebar.error("❌ Không kết nối được. Kiểm tra URL/Token trong .env")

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

elif run_btn and menu == "Tạo Test Item":
    if not JIRA_URL or not JIRA_TOKEN:
        st.error("❌ Chưa cấu hình Jira trong file .env")
    else:
        with st.spinner("⏳ Đang lấy dữ liệu từ Jira..."):
            try:
                # 1. Fetch data from Jira
                source_df = fetch_jira_issues(jql_input, max_results=100)
                
                if source_df.empty:
                    st.warning("⚠️ Không tìm thấy issue nào để tạo test item.")
                    st.stop()
                
                st.info(f"✅ Đã lấy {len(source_df)} issues từ Jira. Đang tiến hành tạo Test Items...")

                # 2. AI Generation
                # Chuẩn bị dữ liệu rút gọn để gửi AI
                jira_data = source_df[['Key', 'Summary', 'Description']].to_dict(orient='records')
                
                prompt = f"""Bạn là một Test Engineer chuyên nghiệp. 
Dựa trên danh sách các Jira Issues dưới đây, hãy tạo ra các Test Items chi tiết.
Mỗi Jira Issue có thể tạo ra một hoặc nhiều Test Items.

DỮ LIỆU ĐẦU VÀO:
{json.dumps(jira_data, ensure_ascii=False)[:15000]}

YÊU CẦU ĐẦU RA (Chỉ trả về JSON thuần):
[
  {{
    "jira_key": "Mã issue",
    "test_item_name": "Tên Test Item ngắn gọn, rõ ràng",
    "pre_condition": "Điều kiện tiên quyết",
    "steps": ["Bước 1...", "Bước 2..."],
    "expected_result": "Kết quả mong đợi",
    "priority": "High/Medium/Low"
  }}
]"""

                response = model.generate_content(prompt)
                text = response.text.strip()

                # Parse JSON
                if "```json" in text:
                    text = text.split("```json")[1].split("```")[0].strip()
                elif "```" in text:
                    text = text.split("```")[1].strip()

                generated_items = json.loads(text)
                
                if generated_items:
                    gen_df = pd.DataFrame(generated_items)
                    
                    # Chỉnh sửa hiển thị Steps từ list sang string để đẹp hơn trong dataframe
                    display_df = gen_df.copy()
                    display_df['steps'] = display_df['steps'].apply(lambda x: "\n".join(x) if isinstance(x, list) else x)

                    st.markdown("### 📋 Danh sách Test Items được tạo tự động")
                    
                    # Hiển thị Metrics
                    c1, c2 = st.columns(2)
                    c1.metric("Số Issue gốc", len(source_df))
                    c2.metric("Số Test Item tạo ra", len(gen_df))

                    st.dataframe(display_df, use_container_width=True)

                    # Download
                    csv = gen_df.to_csv(index=False).encode('utf-8')
                    st.download_button(
                        label="📥 Tải Test Items (CSV)",
                        data=csv,
                        file_name=f"test_items_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
                        mime="text/csv"
                    )
                else:
                    st.warning("🤖 AI không thể tạo ra test item nào từ dữ liệu này.")

            except Exception as e:
                st.error(f"❌ Lỗi khi tạo Test Item: {str(e)}")

else:
    if menu == "So sánh tương đồng":
        st.info("👈 Cấu hình JQL, upload file Excel rồi nhấn **Chạy Phân Tích**")
    else:
        st.info("👈 Nhập JQL để lấy Requirement/User Story từ Jira và nhấn **Chạy Tạo Test Item**")
    
    # Hiển thị hướng dẫn JQL
    with st.expander("📖 Ví dụ JQL thường dùng"):
        st.code("""
-- Toàn bộ project
project = "VF6" ORDER BY created DESC

-- Chỉ lấy issue type Test
project = "VF6" AND issuetype = "Test" ORDER BY created DESC

-- Lọc theo label hoặc component
project = "VF6" AND labels = "test-plan" ORDER BY created DESC

-- Chỉ lấy issues đang Active
project = "VF6" AND status != "Done" ORDER BY created DESC
        """, language="sql")

st.caption("Powered by Jira Server API + Gemini 2.5 Flash + Streamlit")