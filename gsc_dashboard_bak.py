# gsc_dashboard.py
import streamlit as st
import streamlit_authenticator as stauth
import pandas as pd
from datetime import date, timedelta
from google.oauth2 import service_account
from googleapiclient.discovery import build
from urllib.parse import unquote

# ---------------------------
# 1) Search Console API 연결
# ---------------------------
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]

@st.cache_resource
def get_sc_service():
    """Search Console API service 객체 생성"""
    creds = service_account.Credentials.from_service_account_file(
        "service_account.json",
        scopes=SCOPES,
    )
    service = build("searchconsole", "v1", credentials=creds)
    return service


# ---------------------------
# 2) 주차/날짜 매핑 로드
# ---------------------------
@st.cache_data
def load_date_mapping():
    df = pd.read_excel("date.xlsx", sheet_name="Sheet1")
    df["날짜"] = pd.to_datetime(df["날짜"])
    # 필요한 컬럼만 사용 (날짜, 주차, 주차표기)
    return df[["날짜", "주차", "주차표기"]]


# ---------------------------
# 3) Search Analytics 데이터 호출
# ---------------------------
def fetch_search_analytics(service, site_url, start_date, end_date,
                           dimensions, row_limit=25000):
    """
    Search Console Search Analytics 데이터를 DataFrame으로 반환
    dimensions 예시:
      - ["date", "query"]
      - ["date", "page"]
    """
    request = {
        "startDate": start_date.strftime("%Y-%m-%d"),
        "endDate": end_date.strftime("%Y-%m-%d"),
        "dimensions": dimensions,
        "rowLimit": row_limit,
    }

    response = (
        service.searchanalytics()
        .query(siteUrl=site_url, body=request)
        .execute()
    )

    rows = response.get("rows", [])
    if not rows:
        return pd.DataFrame()

    records = []
    for r in rows:
        keys = r.get("keys", [])
        record = {
            "clicks": r.get("clicks", 0),
            "impressions": r.get("impressions", 0),
            "ctr": r.get("ctr", 0.0),
            "position": r.get("position", 0.0),
        }

        # dimensions 순서대로 key를 컬럼에 매핑
        for dim_name, key in zip(dimensions, keys):
            if dim_name == "date":
                record["date"] = pd.to_datetime(key)
            elif dim_name == "query":
                record["query"] = key
            elif dim_name == "page":
                record["page"] = key
            else:
                record[dim_name] = key

        records.append(record)

    df = pd.DataFrame(records)
    return df


# ---------------------------
# 4) 브랜드 / 비브랜드 분류
# ---------------------------
BRAND_PATTERNS = ["고도", "godo", "nhn", "샵바이", "shopby", "shop by", "엔에이치엔커머스", "rhehahf", "해드림"]

def classify_brand_keyword(query: str) -> str:
    q_lower = query.lower()
    # 한글/영문 둘 다 체크
    if ("고도" in query
        or "샵바이" in query
        or "godo" in q_lower
        or "nhn" in q_lower
        or "shopby" in q_lower
        or "shop by" in q_lower
        or "rhehahf" in q_lower
        or "엔에이치엔커머스" in q_lower
        or "해드림" in q_lower
    ):
        return "브랜드"
    else:
        return "비브랜드"

def add_brand_flag(df: pd.DataFrame) -> pd.DataFrame:
    if "query" not in df.columns:
        return df
    df = df.copy()
    df["브랜드구분"] = df["query"].apply(classify_brand_keyword)
    return df


# ---------------------------
# 5) GSC 데이터 + 주차 매핑 머지
# ---------------------------
def attach_week_info(df: pd.DataFrame, date_map: pd.DataFrame) -> pd.DataFrame:
    """
    GSC 데이터에 '주차', '주차표기'를 붙인다.
    df: GSC 데이터 (date 컬럼 필수)
    date_map: date.xlsx 로드한 DataFrame
    """
    if "date" not in df.columns:
        return df

    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    merged = df.merge(
        date_map,
        left_on="date",
        right_on="날짜",
        how="left",
    )
    merged = merged.drop(columns=["날짜"])
    return merged


# ---------------------------
# 6) 표 포맷팅 (한글 헤더, %, 디코딩 등)
# ---------------------------
def format_table_for_display(df: pd.DataFrame) -> pd.DataFrame:
    """
    화면에 보여줄 때만 사용하는 포맷팅:
    - 날짜: yyyy-mm-dd
    - CTR: %로 변환 후 소수점 버림
    - 다른 숫자 소수점 버림
    - 컬럼명 한글로 변경
    - 페이지 URL 디코딩
    """
    if df.empty:
        return df

    df = df.copy()

    # 날짜 포맷
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        df.rename(columns={"date": "날짜"}, inplace=True)

    # 페이지 URL 디코딩
    if "page" in df.columns:
        df["page"] = df["page"].astype(str).apply(unquote)
        df.rename(columns={"page": "페이지 URL"}, inplace=True)

    # 검색어
    if "query" in df.columns:
        df.rename(columns={"query": "검색어"}, inplace=True)

    # 기본 지표들
    if "clicks" in df.columns:
        df["clicks"] = df["clicks"].astype(int)
        df.rename(columns={"clicks": "클릭수"}, inplace=True)

    if "impressions" in df.columns:
        df["impressions"] = df["impressions"].astype(int)
        df.rename(columns={"impressions": "노출수"}, inplace=True)

    if "ctr" in df.columns:
        # 0~1 → 0~100 으로 변환 후 소수점 버림
        df["ctr"] = (df["ctr"] * 100).astype(int)
        df.rename(columns={"ctr": "클릭률(%)"}, inplace=True)

    if "position" in df.columns:
        df["position"] = df["position"].astype(int)
        df.rename(columns={"position": "평균순위"}, inplace=True)

    # 컬럼 순서 정리
    preferred_order = [
        col
        for col in ["날짜", "주차", "주차표기", "브랜드구분", "검색어", "페이지 URL",
                    "클릭수", "노출수", "클릭률(%)", "평균순위"]
        if col in df.columns
    ]
    other_cols = [c for c in df.columns if c not in preferred_order]
    df = df[preferred_order + other_cols]

    return df


# ---------------------------
# 7) 인기 키워드/페이지 (일/주별)
# ---------------------------
def get_daily_popular_keywords(df_keywords: pd.DataFrame, top_n=20):
    """일자별 인기 키워드: date, query 기준으로 클릭수 상위 N개"""
    if df_keywords.empty:
        return df_keywords

    df_keywords = df_keywords.sort_values(
        by=["date", "clicks"], ascending=[True, False]
    )
    result = (
        df_keywords.groupby("date", as_index=False)
        .head(top_n)
        .reset_index(drop=True)
    )
    return result

def get_daily_popular_pages(df_pages: pd.DataFrame, top_n=20):
    """일자별 인기 페이지"""
    if df_pages.empty:
        return df_pages

    df_pages = df_pages.sort_values(
        by=["date", "clicks"], ascending=[True, False]
    )
    result = (
        df_pages.groupby("date", as_index=False)
        .head(top_n)
        .reset_index(drop=True)
    )
    return result

def get_weekly_popular_keywords(df_keywords: pd.DataFrame, top_n=20):
    """주별 인기 키워드"""
    if df_keywords.empty:
        return df_keywords

    df_keywords = df_keywords.dropna(subset=["주차"])
    df_keywords = df_keywords.sort_values(
        by=["주차", "clicks"], ascending=[True, False]
    )
    result = (
        df_keywords.groupby("주차", as_index=False)
        .head(top_n)
        .reset_index(drop=True)
    )
    return result

def get_weekly_popular_pages(df_pages: pd.DataFrame, top_n=20):
    """주별 인기 페이지"""
    if df_pages.empty:
        return df_pages

    df_pages = df_pages.dropna(subset=["주차"])
    df_pages = df_pages.sort_values(
        by=["주차", "clicks"], ascending=[True, False]
    )
    result = (
        df_pages.groupby("주차", as_index=False)
        .head(top_n)
        .reset_index(drop=True)
    )
    return result


# ---------------------------
# 8) 브랜드 트렌드 (일/주)
# ---------------------------
def build_daily_brand_trend(df_keywords: pd.DataFrame) -> pd.DataFrame:
    """일별 브랜드/비브랜드별 클릭/노출 추이"""
    if df_keywords.empty:
        return df_keywords

    grouped = (
        df_keywords
        .groupby(["date", "브랜드구분"], as_index=False)
        .agg(
            clicks=("clicks", "sum"),
            impressions=("impressions", "sum"),
            avg_position=("position", "mean"),
        )
    )
    return grouped

def build_weekly_brand_trend(df_keywords: pd.DataFrame) -> pd.DataFrame:
    """주별 브랜드/비브랜드별 클릭/노출 추이"""
    if df_keywords.empty:
        return df_keywords

    df_keywords = df_keywords.dropna(subset=["주차"])
    grouped = (
        df_keywords
        .groupby(["주차", "주차표기", "브랜드구분"], as_index=False)
        .agg(
            clicks=("clicks", "sum"),
            impressions=("impressions", "sum"),
            avg_position=("position", "mean"),
        )
    )
    return grouped


# ---------------------------
# 9) 기간 전체 인기 키워드/페이지
# ---------------------------
def get_overall_popular_keywords(df_keywords: pd.DataFrame, top_n=50) -> pd.DataFrame:
    """
    선택한 기간 전체 기준 인기 키워드 TOP N
    (날짜/주차 상관 없이 키워드 한 번씩만 나오게)
    """
    if df_keywords.empty:
        return df_keywords

    grouped = (
        df_keywords
        .groupby(["브랜드구분", "query"], as_index=False)
        .agg(
            clicks=("clicks", "sum"),
            impressions=("impressions", "sum"),
            avg_position=("position", "mean"),
        )
    )

    grouped["ctr"] = grouped.apply(
        lambda r: r["clicks"] / r["impressions"] if r["impressions"] > 0 else 0,
        axis=1,
    )

    grouped = grouped.sort_values("clicks", ascending=False).head(top_n).reset_index(drop=True)
    return grouped

def get_overall_popular_pages(df_pages: pd.DataFrame, top_n=50) -> pd.DataFrame:
    """
    선택한 기간 전체 기준 인기 페이지 TOP N
    (날짜/주차 상관 없이 페이지 한 번씩만 나오게)
    """
    if df_pages.empty:
        return df_pages

    grouped = (
        df_pages
        .groupby("page", as_index=False)
        .agg(
            clicks=("clicks", "sum"),
            impressions=("impressions", "sum"),
            avg_position=("position", "mean"),
        )
    )

    grouped["ctr"] = grouped.apply(
        lambda r: r["clicks"] / r["impressions"] if r["impressions"] > 0 else 0,
        axis=1,
    )

    grouped = grouped.sort_values("clicks", ascending=False).head(top_n).reset_index(drop=True)
    return grouped


# ---------------------------
# 10) 메인 앱
# ---------------------------
def main():
    st.set_page_config(page_title="Search Console 대시보드", layout="wide")
    st.title("🔍 Google Search Console 대시보드 (브랜드 vs 비브랜드)")

    service = get_sc_service()
    date_map = load_date_mapping()

    # 사이드바 필터
    st.sidebar.header("설정")

    raw_site_url = st.sidebar.text_input(
        "Search Console 사이트 URL",
        value="sc-domain:nhn-commerce.com",  # 실제 도메인으로 교체
    )
    site_url = raw_site_url.strip()
    if site_url and not site_url.startswith(("http://", "https://", "sc-domain:")):
        site_url = "https://" + site_url

    today = date.today()
    default_start = today - timedelta(days=30)

    start_date = st.sidebar.date_input("시작일", default_start)
    end_date = st.sidebar.date_input("종료일", today)

    granularity = st.sidebar.radio("기간 단위", ["일별", "주별"], horizontal=True)
    data_type = st.sidebar.radio("데이터 타입", ["키워드", "페이지"], horizontal=True)

    brand_options = ["브랜드", "비브랜드"]
    brand_filter = st.sidebar.multiselect(
        "브랜드 필터",
        brand_options,
        default=brand_options,
    )

    if st.sidebar.button("데이터 불러오기"):
        with st.spinner("Search Console 데이터 불러오는 중..."):
            # -----------------------
            # 키워드 데이터
            # -----------------------
            if data_type == "키워드":
                df_keywords = fetch_search_analytics(
                    service,
                    site_url,
                    start_date,
                    end_date,
                    dimensions=["date", "query"],
                )

                if df_keywords.empty:
                    st.warning("키워드 데이터가 없습니다.")
                    return

                # 브랜드 구분 + 주차 매핑
                df_keywords = add_brand_flag(df_keywords)
                df_keywords = attach_week_info(df_keywords, date_map)

                # 브랜드 필터 적용
                df_keywords = df_keywords[df_keywords["브랜드구분"].isin(brand_filter)]

                # 집계 테이블들
                daily_popular_kw = get_daily_popular_keywords(df_keywords)
                weekly_popular_kw = get_weekly_popular_keywords(df_keywords)
                daily_trend = build_daily_brand_trend(df_keywords)
                weekly_trend = build_weekly_brand_trend(df_keywords)
                overall_popular_kw = get_overall_popular_keywords(df_keywords, top_n=50)

                # -----------------------
                # 시각화
                # -----------------------
                if granularity == "일별":
                    st.subheader("일별 브랜드 / 비브랜드 클릭 추이")
                    pivot_daily = (
                        daily_trend
                        .pivot(index="date", columns="브랜드구분", values="clicks")
                        .fillna(0)
                    )
                    st.line_chart(pivot_daily)

                    st.subheader("일별 인기 키워드 (TOP 20)")
                    st.dataframe(format_table_for_display(daily_popular_kw))

                else:  # 주별
                    st.subheader("주별 브랜드 / 비브랜드 클릭 추이")
                    weekly_trend["주차_라벨"] = weekly_trend["주차"] + " (" + weekly_trend["주차표기"] + ")"
                    pivot_weekly = (
                        weekly_trend
                        .pivot(index="주차_라벨", columns="브랜드구분", values="clicks")
                        .fillna(0)
                    )
                    st.bar_chart(pivot_weekly)

                    st.subheader("주별 인기 키워드 (TOP 20)")
                    st.dataframe(format_table_for_display(weekly_popular_kw))

                # 기간 전체 TOP 키워드 (날짜/주차 없이)
                st.subheader("기간 전체 인기 키워드 (TOP 50)")
                st.dataframe(format_table_for_display(overall_popular_kw))

            # -----------------------
            # 페이지 데이터
            # -----------------------
            else:
                df_pages = fetch_search_analytics(
                    service,
                    site_url,
                    start_date,
                    end_date,
                    dimensions=["date", "page"],
                )

                if df_pages.empty:
                    st.warning("페이지 데이터가 없습니다.")
                    return

                df_pages = attach_week_info(df_pages, date_map)

                daily_popular_pages = get_daily_popular_pages(df_pages)
                weekly_popular_pages = get_weekly_popular_pages(df_pages)
                overall_popular_pages = get_overall_popular_pages(df_pages, top_n=50)

                if granularity == "일별":
                    st.subheader("일별 인기 페이지 (TOP 20)")
                    st.dataframe(format_table_for_display(daily_popular_pages))
                else:
                    st.subheader("주별 인기 페이지 (TOP 20)")
                    st.dataframe(format_table_for_display(weekly_popular_pages))

                st.subheader("기간 전체 인기 페이지 (TOP 50)")
                st.dataframe(format_table_for_display(overall_popular_pages))


if __name__ == "__main__":
    main()
