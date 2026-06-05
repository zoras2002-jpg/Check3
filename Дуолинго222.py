# ─────────────────────────────────────────────────────────────
# App Store Reviews Scraper — Streamlit-версия
# Запуск: streamlit run app.py
# ─────────────────────────────────────────────────────────────

import re
import time
import io

import httpx
import pandas as pd
import streamlit as st

# ─── Константы ────────────────────────────────────────────────
DELAY_SECONDS = 0.4
PAGES_RSS     = 10      # Apple RSS: макс. 10 стр × 50 отзывов = 500 на страну
MAX_REVIEWS   = 1000

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
}

ALL_COUNTRIES = [
    "ae", "ag", "ai", "al", "am", "ao", "ar", "at", "au", "az",
    "ba", "bb", "be", "bf", "bg", "bh", "bj", "bm", "bn", "bo",
    "br", "bs", "bt", "bw", "by", "bz", "ca", "cg", "ch", "ci",
    "cl", "cm", "cn", "co", "cr", "cv", "cy", "cz", "de", "dj",
    "dk", "dm", "do", "dz", "ec", "ee", "eg", "es", "et", "fi",
    "fj", "fm", "fr", "gb", "gd", "gh", "gm", "gr", "gt", "gw",
    "gy", "hk", "hn", "hr", "hu", "id", "ie", "il", "in", "iq",
    "is", "it", "jm", "jo", "jp", "ke", "kg", "kh", "kn", "kr",
    "kw", "ky", "kz", "la", "lb", "lc", "lk", "lr", "lt", "lu",
    "lv", "ly", "ma", "md", "mg", "mk", "ml", "mn", "mo", "mr",
    "ms", "mt", "mu", "mv", "mw", "mx", "my", "mz", "na", "ne",
    "ng", "ni", "nl", "no", "np", "nz", "om", "pa", "pe", "pg",
    "ph", "pk", "pl", "pt", "pw", "py", "qa", "ro", "ru", "sa",
    "sb", "sc", "se", "sg", "si", "sk", "sl", "sn", "sr", "st",
    "sv", "sz", "tc", "td", "th", "tj", "tm", "tn", "tr", "tt",
    "tw", "tz", "ug", "us", "uy", "uz", "vc", "ve", "vg",
    "vn", "ye", "za", "zw",
]


# ─── Вспомогательные функции ──────────────────────────────────

def extract_app_id(url: str) -> str | None:
    """Извлекает числовой App ID из ссылки App Store."""
    match = re.search(r'/id(\d+)', url)
    return match.group(1) if match else None


def normalize_entries(raw) -> list[dict]:
    """
    iTunes API иногда возвращает entry как одиночный dict,
    как список, или со строками внутри.
    Всегда возвращаем список только dict-элементов.
    """
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    return [e for e in raw if isinstance(e, dict)]


def fetch_country_reviews(
    client: httpx.Client,
    app_id: str,
    country: str
) -> list[dict]:
    """Собирает отзывы из одной страны через iTunes RSS API."""
    reviews = []

    for page in range(1, PAGES_RSS + 1):
        url = (
            f"https://itunes.apple.com/{country}/rss/customerreviews/"
            f"page={page}/id={app_id}/sortby=mostrecent/json"
        )
        try:
            response = client.get(url, headers=HEADERS, timeout=20)
            if response.status_code == 404:
                break
            if response.status_code != 200:
                break

            raw_entries = response.json().get("feed", {}).get("entry")
            entries     = normalize_entries(raw_entries)

        except httpx.TimeoutException:
            break
        except Exception:
            break

        if not entries:
            break

        for entry in entries:
            # Пропускаем метаданные приложения — нет ключа "im:rating"
            if "im:rating" not in entry or "content" not in entry:
                continue
            try:
                rating = int(entry["im:rating"]["label"])
                text   = entry["content"]["label"].strip()
                if text:
                    reviews.append({
                        "rating":  rating,
                        "review":  text,
                        "country": country.upper(),
                    })
            except (KeyError, ValueError, TypeError):
                continue

        time.sleep(DELAY_SECONDS)

    return reviews


def collect_reviews(
    app_id: str,
    countries: list[str],
    max_reviews: int,
    progress_bar,
    status_text,
    log_area,
) -> list[dict]:
    """
    Основной сбор: обходит страны, дедуплицирует,
    обновляет Streamlit-виджеты прогресса в реальном времени.
    """
    all_reviews     = []
    seen_texts      = set()
    countries_ok    = 0
    countries_skip  = 0
    total           = len(countries)
    log_lines       = []

    with httpx.Client(follow_redirects=True) as client:

        # ── Предварительная проверка приложения ──
        check_url = (
            f"https://itunes.apple.com/{countries[0]}/rss/customerreviews/"
            f"page=1/id={app_id}/sortby=mostrecent/json"
        )
        try:
            resp = client.get(check_url, headers=HEADERS, timeout=20)
            if resp.status_code == 404:
                raise ValueError(
                    f"❌ Приложение с ID **{app_id}** не найдено. "
                    f"Проверьте правильность ссылки."
                )
        except ValueError:
            raise
        except Exception as e:
            raise ValueError(f"❌ Ошибка соединения с iTunes API: {e}")

        # ── Основной цикл по странам ──
        for idx, country in enumerate(countries, start=1):
            if len(all_reviews) >= max_reviews:
                log_lines.append(f"✅ Достигнут лимит {max_reviews} отзывов.")
                log_area.markdown("\n\n".join(log_lines))
                break

            try:
                country_reviews = fetch_country_reviews(client, app_id, country)
            except Exception as e:
                log_lines.append(
                    f"⚠️ [{idx}/{total}] {country.upper()} — ошибка: {e}"
                )
                log_area.markdown("\n\n".join(log_lines))
                countries_skip += 1
                continue

            added = 0
            for rev in country_reviews:
                if (
                    rev["review"] not in seen_texts
                    and len(all_reviews) < max_reviews
                ):
                    all_reviews.append(rev)
                    seen_texts.add(rev["review"])
                    added += 1

            if added > 0:
                countries_ok += 1
                log_lines.append(
                    f"🌍 [{idx}/{total}] **{country.upper()}** "
                    f"— +{added} отзывов | Итого: **{len(all_reviews)}**"
                )
                log_area.markdown("\n\n".join(log_lines))
            else:
                countries_skip += 1

            # Обновляем прогресс-бар и счётчик
            progress_bar.progress(idx / total)
            status_text.markdown(
                f"⏳ Обработано стран: **{idx}/{total}** | "
                f"Собрано отзывов: **{len(all_reviews)}**"
            )

    return all_reviews


def df_to_csv_bytes(df: pd.DataFrame) -> bytes:
    """Конвертирует DataFrame в CSV-байты с utf-8-sig и разделителем ;"""
    buffer = io.BytesIO()
    df.to_csv(buffer, index=False, encoding="utf-8-sig", sep=";")
    return buffer.getvalue()


# ─── Streamlit UI ─────────────────────────────────────────────

st.set_page_config(
    page_title="App Store Reviews Scraper",
    page_icon="🍎",
    layout="centered",
)

st.title("🍎 App Store Reviews Scraper")
st.markdown(
    "Сбор отзывов из App Store через iTunes RSS API.  \n"
    "Без ключей, без авторизации — только публичные данные."
)
st.divider()

# ── Инициализация session_state ──
# Нужно, чтобы результаты не сбрасывались при перерисовке интерфейса
if "reviews_df"  not in st.session_state:
    st.session_state["reviews_df"]  = None
if "app_id"      not in st.session_state:
    st.session_state["app_id"]      = ""
if "scraping_done" not in st.session_state:
    st.session_state["scraping_done"] = False

# ── Форма ввода ──
with st.form("input_form"):
    url_input = st.text_input(
        "🔗 Ссылка на приложение в App Store",
        placeholder="https://apps.apple.com/ru/app/example/id123456789",
    )

    region_choice = st.radio(
        "🌍 Регион сбора отзывов",
        options=["Только Россия 🇷🇺", "Все страны 🌐"],
        horizontal=True,
    )

    submitted = st.form_submit_button("▶️ Начать сбор", use_container_width=True)

# ── Обработка формы ──
if submitted:
    # Сбрасываем предыдущие результаты
    st.session_state["reviews_df"]    = None
    st.session_state["scraping_done"] = False

    # Валидация ссылки
    if "apps.apple.com" not in url_input:
        st.error("❌ Ссылка должна быть с сайта **apps.apple.com**. Попробуйте снова.")
        st.stop()

    app_id = extract_app_id(url_input)
    if not app_id:
        st.error(
            "❌ Не удалось найти **App ID** в ссылке.  \n"
            "Ожидаемый формат: `.../id123456789`"
        )
        st.stop()

    st.session_state["app_id"] = app_id

    # Выбор списка стран
    countries = ["ru"] if "Россия" in region_choice else ALL_COUNTRIES

    st.info(
        f"🔎 App ID: **{app_id}** | "
        f"Регион: **{'RU' if len(countries) == 1 else f'все страны ({len(countries)})'} ** | "
        f"Цель: **{MAX_REVIEWS}** отзывов"
    )

    # ── Виджеты прогресса ──
    progress_bar = st.progress(0.0)
    status_text  = st.empty()
    log_area     = st.empty()

    status_text.markdown("⏳ Запускаем сбор...")

    # ── Запуск сбора ──
    try:
        reviews = collect_reviews(
            app_id      = app_id,
            countries   = countries,
            max_reviews = MAX_REVIEWS,
            progress_bar= progress_bar,
            status_text = status_text,
            log_area    = log_area,
        )
    except ValueError as e:
        st.error(str(e))
        st.stop()

    progress_bar.progress(1.0)

    if not reviews:
        st.warning(
            "⚠️ Отзывы не найдены.  \n"
            "Возможные причины: неверный App ID, "
            "приложение недоступно в выбранных регионах, "
            "или у него ещё нет отзывов."
        )
        st.stop()

    # ── Формируем DataFrame ──
    df = pd.DataFrame(reviews[:MAX_REVIEWS])
    if len(countries) == 1:
        df = df[["rating", "review"]]
    else:
        df = df[["rating", "review", "country"]]

    st.session_state["reviews_df"]    = df
    st.session_state["scraping_done"] = True

    total_found = len(df)
    if total_found < MAX_REVIEWS:
        status_text.markdown(
            f"ℹ️ Найдено отзывов меньше {MAX_REVIEWS}: собрано **{total_found}**."
        )
    else:
        status_text.markdown(f"✅ Сбор завершён! Собрано **{total_found}** отзывов.")


# ── Блок результатов — показываем, пока df в session_state ──
if st.session_state["scraping_done"] and st.session_state["reviews_df"] is not None:

    df     = st.session_state["reviews_df"]
    app_id = st.session_state["app_id"]

    st.divider()
    st.subheader("📊 Результаты")

    # Метрики
    col1, col2, col3 = st.columns(3)
    col1.metric("Всего отзывов",   len(df))
    col2.metric("Средняя оценка",  f"{df['rating'].mean():.2f} ⭐")
    col3.metric("Уникальных стран",
                df["country"].nunique() if "country" in df.columns else 1)

    # Распределение оценок
    st.markdown("**⭐ Распределение оценок:**")
    rating_counts = df["rating"].value_counts().sort_index()
    st.bar_chart(rating_counts)

    # Топ стран (только при режиме "все страны")
    if "country" in df.columns:
        st.markdown("**🌍 Топ-10 стран по числу отзывов:**")
        st.dataframe(
            df["country"].value_counts().head(10).rename("Отзывов"),
            use_container_width=True,
        )

    # Превью таблицы
    st.markdown("**📋 Превью (первые 50 строк):**")
    st.dataframe(df.head(50), use_container_width=True)

    # Кнопка скачивания CSV
    csv_bytes = df_to_csv_bytes(df)
    filename  = f"reviews_{app_id}.csv"

    st.download_button(
        label     = "⬇️ Скачать CSV",
        data      = csv_bytes,
        file_name = filename,
        mime      = "text/csv",
        use_container_width=True,
        type      = "primary",
    )
    st.caption(f"Файл: `{filename}` | Кодировка: UTF-8 BOM | Разделитель: `;`")
