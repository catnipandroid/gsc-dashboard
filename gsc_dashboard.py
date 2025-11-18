import streamlit as st
st.set_page_config(page_title="GSC Dashboard", layout="wide")

import pandas as pd
import streamlit_authenticator as stauth
from datetime import date, timedelta
from google.oauth2 import service_account
from googleapiclient.discovery import build
from urllib.parse import unquote


# =========================================================
# 0) 로그인 & 인증 (streamlit-authenticator 0.4.2 방식)
# =========================================================

# ⚠️ 비밀번호는 반드시 bcrypt hash 로!
credentials = {
    "usernames": {
        "jaehyun": {
            "name": "재현",
            "password": "$2b$12$WVeDr4FKFI/dKznKSHcmuObL8rNbDBdmhPaIa0guGl1ZMoaP3N5Jq"
            # 위 자리에 본인이 생성한 hash 로 교체하면 됨
        }
    }
}

authenticator = stauth.Authenticate(
    credentials,
    "gsc_cookie",   # cookie 이름
    "abcdef",       # 임의의 key
    1               # 쿠키 만료일 (days)
)

# 🔑 0.4.2에서는 login()이 tuple을 리턴하는 게 아니라
#    st.session_state["authentication_status"] 등에 값을 넣어줌
authenticator.login()   # 기본: form_name="Login", location="main"

auth_status = st.session_state.get("authentication_status", None)
name = st.session_state.get("name", None)
username = st.session_state.get("username", None)

if auth_status is False:
    st.error("❌ 아이디 또는 비밀번호가 잘못되었습니다.")
    st.stop()
elif auth_status is None:
    st.warning("🔐 로그인 후 이용해주세요.")
    st.stop()

# 로그인 성공 시
authenticator.logout("로그아웃", "sidebar")
st.success(f"환영합니다, {name}님!")


# =========================================================
# 1) Search Console API 연결
# =========================================================
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]

@st.cache_resource
def get_sc_service():
    creds = service_account.Credentials.from_service_account_info(
        st.secrets["gcp_service_account"],
        scopes=SCOPES,
    )
    return build("searchconsole", "v1", credentials=creds)


# =========================================================
# 2) 주차 매핑 로드
# =========================================================
@st.cache_data
def load_date_mapping():
    df = pd.read_excel("date.xlsx")
    df["날짜"] = pd.to_datetime(df["날짜"])
    return df[["날짜", "주차", "주차표기"]]


# =========================================================
# 3) GSC API 호출 함수
# =========================================================
def fetch_search_analytics(service, site_url, start_date, end_date, dimensions):
    body = {
        "startDate": start_date.strftime("%Y-%m-%d"),
        "endDate": end_date.strftime("%Y-%m-%d"),
        "dimensions": dimensions,
        "rowLimit": 25000,
    }
    response = service.searchanalytics().query(siteUrl=site_url, body=body).execute()

    rows = response.get("rows", [])
    if not rows:
        return pd.DataFrame()

    data = []
    for r in rows:
        keys = r.get("keys", [])
        row = {
            "clicks": r.get("clicks", 0),
            "impressions": r.get("impressions", 0),
            "ctr": r.get("ctr", 0.0),
            "position": r.get("position", 0.0),
        }
        for dim, key in zip(dimensions, keys):
            row[dim] = key
        data.append(row)

    df = pd.DataFrame(data)
    if "date" in df:
        df["date"] = pd.to_datetime(df["date"])

    return df


# =========================================================
# 4) 브랜드 / 비브랜드 분류
# =========================================================
BRAND_PATTERNS = [
    "고도", "샵바이", "godo", "nhn", "shopby", "shop by",
    "엔에이치엔커머스", "해드림", "rhehahf"
]

def classify_brand(query):
    q = query.lower()
    return "브랜드" if any(p in query or p in q for p in BRAND_PATTERNS) else "비브랜드"

def add_brand_flag(df):
    if "query" not in df:
        return df
    df = df.copy()
    df["브랜드구분"] = df["query"].apply(classify_brand)
    return df


# =========================================================
# 5) 주차정보 merge
# =========================================================
def attach_week_info(df, date_map):
    if "date" not in df:
        return df
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    return df.merge(
        date_map,
        left_on="date",
        right_on="날짜",
        how="left"
    ).drop(columns=["날짜"])


# =========================================================
# 6) 표 포맷팅
# =========================================================
def format_table(df):
    if df.empty:
        return df
    df = df.copy()

    if "date" in df:
        df["날짜"] = df["date"].dt.strftime("%Y-%m-%d")
        df = df.drop(columns=["date"])

    if "query" in df:
        df.rename(columns={"query": "검색어"}, inplace=True)

    if "page" in df:
        df["페이지 URL"] = df["page"].apply(unquote)
        df = df.drop(columns=["page"])

    if "clicks" in df:
        df["클릭수"] = df["clicks"].astype(int)
        df = df.drop(columns=["clicks"])

    if "impressions" in df:
        df["노출수"] = df["impressions"].astype(int)
        df = df.drop(columns=["impressions"])

    if "ctr" in df:
        df["클릭률(%)"] = (df["ctr"] * 100).astype(int)
        df = df.drop(columns=["ctr"])

    if "position" in df:
        df["평균순위"] = df["position"].astype(int)
        df = df.drop(columns=["position"])

    return df


# =========================================================
# 7) 인기 키워드 / 페이지
# =========================================================
def daily_top(df):
    return (
        df.sort_values(["date", "clicks"], ascending=[True, False])
          .groupby("date")
          .head(20)
    )

def weekly_top(df):
    df = df.dropna(subset=["주차"])
    return (
        df.sort_values(["주차", "clicks"], ascending=[True, False])
          .groupby("주차")
          .head(20)
    )


# =========================================================
# 8) 트렌드
# =========================================================
def trend_daily(df):
    return df.groupby(["date", "브랜드구분"], as_index=False).agg({"clicks": "sum"})

def trend_weekly(df):
    df = df.dropna(subset=["주차"])
    return df.groupby(["주차", "브랜드구분"], as_index=False).agg({"clicks": "sum"})


# =========================================================
# 9) 전체 인기 TOP50
# =========================================================
def overall_keywords(df):
    g = df.groupby(["브랜드구분", "query"], as_index=False).agg({
        "clicks": "sum",
        "impressions": "sum",
        "position": "mean",
    })
    g["ctr"] = g["clicks"] / g["impressions"]
    return g.sort_values("clicks", ascending=False).head(50)

def overall_pages(df):
    g = df.groupby("page", as_index=False).agg({
        "clicks": "sum",
        "impressions": "sum",
        "position": "mean",
    })
    g["ctr"] = g["clicks"] / g["impressions"]
    return g.sort_values("clicks", ascending=False).head(50)


# =========================================================
# 10) UI 구성
# =========================================================
st.title("🔍 Google Search Console 대시보드 (브랜드 vs 비브랜드)")

service = get_sc_service()
date_map = load_date_mapping()

# ---- Sidebar ----
st.sidebar.header("검색 옵션")

site_url = st.sidebar.text_input("Search Console URL", "sc-domain:nhn-commerce.com")

start_date = st.sidebar.date_input("시작일", date.today() - timedelta(days=30))
end_date = st.sidebar.date_input("종료일", date.today())

mode = st.sidebar.radio("데이터 타입", ["키워드", "페이지"])
unit = st.sidebar.radio("기간 단위", ["일별", "주별"])

brand_filter = st.sidebar.multiselect(
    "브랜드 구분",
    ["브랜드", "비브랜드"],
    ["브랜드", "비브랜드"],
)

# ---- 버튼 ----
if st.sidebar.button("데이터 불러오기"):
    with st.spinner("GSC 데이터 로딩 중..."):

        # ----------------- 키워드 모드 -----------------
        if mode == "키워드":

            df = fetch_search_analytics(service, site_url, start_date, end_date, ["date", "query"])
            if df.empty:
                st.warning("키워드 데이터가 없습니다.")
                st.stop()

            df = add_brand_flag(df)
            df = attach_week_info(df, date_map)
            df = df[df["브랜드구분"].isin(brand_filter)]

            daily_kw = daily_top(df)
            weekly_kw = weekly_top(df)
            daily_tr = trend_daily(df)
            weekly_tr = trend_weekly(df)
            overall_kw = overall_keywords(df)

            if unit == "일별":
                st.subheader("📈 일별 브랜드/비브랜드 클릭 추이")
                chart = daily_tr.pivot(index="date", columns="브랜드구분", values="clicks")
                st.line_chart(chart)

                st.subheader("🔥 일별 인기 키워드 TOP20")
                st.dataframe(format_table(daily_kw))

            else:
                st.subheader("📊 주별 브랜드/비브랜드 클릭 추이")
                chart = weekly_tr.pivot(index="주차", columns="브랜드구분", values="clicks")
                st.bar_chart(chart)

                st.subheader("🔥 주별 인기 키워드 TOP20")
                st.dataframe(format_table(weekly_kw))

            st.subheader("🏆 전체 인기 키워드 TOP50")
            st.dataframe(format_table(overall_kw))

        # ----------------- 페이지 모드 -----------------
        else:
            df = fetch_search_analytics(service, site_url, start_date, end_date, ["date", "page"])
            if df.empty:
                st.warning("페이지 데이터가 없습니다.")
                st.stop()

            df = attach_week_info(df, date_map)

            daily_pg = daily_top(df)
            weekly_pg = weekly_top(df)
            overall_pg = overall_pages(df)

            if unit == "일별":
                st.subheader("🔥 일별 인기 페이지 TOP20")
                st.dataframe(format_table(daily_pg))
            else:
                st.subheader("🔥 주별 인기 페이지 TOP20")
                st.dataframe(format_table(weekly_pg))

            st.subheader("🏆 전체 인기 페이지 TOP50")
            st.dataframe(format_table(overall_pg))
