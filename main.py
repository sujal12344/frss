import os
import pickle
import re
import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from nltk.stem import PorterStemmer

# Page config
st.set_page_config(page_title="Fake Review Detection", layout="wide")

# Constants
MODELS_DIR = "models"
SCRAPER_API_KEY = "2e3a0b27898501a44e5f18eff3e1775d"
ps = PorterStemmer()

# ==================== HELPER FUNCTIONS ====================


def clean_text(text) -> str:
    """Clean and preprocess text for model prediction"""
    if text is None or pd.isna(text):
        return ""

    text = str(text)

    # Remove "Read more" and similar patterns from scraped reviews
    text = re.sub(r"\s*read\s+more\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*\.\.\.\s*read\s+more\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*see\s+more\s*$", "", text, flags=re.IGNORECASE)

    # Remove URLs
    text = re.sub(r"http\S+", " ", text)
    # Remove special characters
    text = re.sub(r"[^a-zA-Z\s]", " ", text)
    # Remove extra spaces
    text = re.sub(r"\s+", " ", text).strip()
    # Lowercase
    text = text.lower()
    # Stemming
    words = [ps.stem(word) for word in text.split()]

    return " ".join(words)


@st.cache_resource
def load_available_models():
    """Load all available trained models from the models directory"""
    models = {}
    if not os.path.exists(MODELS_DIR):
        st.error(f"❌ Models directory '{MODELS_DIR}' not found!")
        return models

    # Dynamically discover all .pkl files in the directory
    try:
        for filename in os.listdir(MODELS_DIR):
            if filename.endswith(".pkl") and filename != "models_summary.pkl":
                model_name = filename[:-4]  # Remove .pkl extension
                model_path = os.path.join(MODELS_DIR, filename)
                try:
                    with open(model_path, "rb") as f:
                        models[model_name] = pickle.load(f)
                except Exception as e:
                    st.warning(f"⚠️ Could not load {model_name}: {e}")
    except Exception as e:
        st.error(f"❌ Error scanning models directory: {e}")

    return models


@st.cache_resource
def load_model_metrics():
    """Load model performance metrics"""
    metrics_path = os.path.join(MODELS_DIR, "models_summary.pkl")
    if os.path.exists(metrics_path):
        try:
            with open(metrics_path, "rb") as f:
                return pickle.load(f)
        except:
            return {}
    return {}


def predict_review(text, models, ensemble=True):
    """
    Predict if a review is Fake or Genuine
    Returns: prediction (0=Fake, 1=Genuine), confidence, individual predictions, prediction times
    """
    start_time = time.time()
    cleaned = clean_text(text)

    if not cleaned:
        return None, None, {}, {}, 0

    predictions = {}
    confidences = {}
    prediction_times = {}

    for model_name, model in models.items():
        try:
            model_start = time.time()
            # Get prediction
            pred = int(model.predict([cleaned])[0])
            predictions[model_name] = pred

            # Get confidence
            try:
                prob = model.predict_proba([cleaned])[0]
                conf = float(max(prob))
            except:
                try:
                    dfv = model.decision_function([cleaned])
                    conf = float(1 / (1 + np.exp(-dfv[0])))
                except:
                    conf = 0.5

            confidences[model_name] = conf
            prediction_times[model_name] = round(
                (time.time() - model_start) * 1000, 2
            )  # ms
        except Exception as e:
            # st.warning(f"Error with {model_name}: {e}")
            print(f"Error with {model_name}: {e}")

    total_time = round((time.time() - start_time) * 1000, 2)  # ms

    if ensemble and len(predictions) > 0:
        # Majority voting
        vote_count = sum(predictions.values())
        final_pred = 1 if vote_count >= len(predictions) / 2 else 0
        avg_conf = sum(confidences.values()) / len(confidences)
        return final_pred, avg_conf, predictions, prediction_times, total_time
    elif len(predictions) > 0:
        # Use first model
        first_model = list(predictions.keys())[0]
        return (
            predictions[first_model],
            confidences[first_model],
            predictions,
            prediction_times,
            total_time,
        )
    else:
        return None, None, {}, {}, 0


def display_metrics_table(
    individual_preds, confidences, metrics, prediction_times, model_names
):
    """Display detailed metrics for each model in table format"""
    table_data = []

    for model_name in model_names:
        if model_name in individual_preds:
            pred = individual_preds[model_name]
            confidence = confidences.get(model_name, 0.0)
            pred_time = prediction_times.get(model_name, 0.0)

            # Get metrics from the metrics dictionary
            model_metrics = metrics.get(model_name, {})
            accuracy = model_metrics.get("accuracy", "N/A")
            precision = model_metrics.get("precision", "N/A")
            recall = model_metrics.get("recall", "N/A")
            f1_score = model_metrics.get("f1_score", "N/A")
            sensitivity = model_metrics.get(
                "sensitivity", model_metrics.get("recall", "N/A")
            )
            # specificity = model_metrics.get('specificity', 'N/A')

            # Format numeric values
            accuracy_str = (
                f"{accuracy:.4f}" if isinstance(accuracy, float) else accuracy
            )
            precision_str = (
                f"{precision:.4f}" if isinstance(precision, float) else precision
            )
            recall_str = f"{recall:.4f}" if isinstance(recall, float) else recall
            f1_str = f"{f1_score:.4f}" if isinstance(f1_score, float) else f1_score
            sensitivity_str = (
                f"{sensitivity:.4f}" if isinstance(sensitivity, float) else sensitivity
            )
            # specificity_str = f"{specificity:.4f}" if isinstance(specificity, float) else specificity

            table_data.append(
                {
                    "Algorithm": model_name,
                    "Prediction": "✅ Genuine" if pred == 1 else "❌ Fake",
                    "Confidence": f"{confidence*100:.2f}%",
                    "Accuracy": accuracy_str,
                    "Precision": precision_str,
                    "Recall": recall_str,
                    "F1-Score": f1_str,
                    "Sensitivity": sensitivity_str,
                    # "Specificity": specificity_str,
                    "Time (ms)": f"{pred_time:.2f}",
                }
            )

    if table_data:
        df_metrics = pd.DataFrame(table_data)
        st.dataframe(df_metrics, use_container_width=True, hide_index=True)
    else:
        st.info("No metrics available")


def display_review_metrics_charts(
    individual_preds, confidences, metrics, prediction_times, model_names, key_prefix=""
):
    """Display graphical representations for review metrics"""
    # Extract confidence and metrics data
    confidence_data = []
    accuracy_data = []
    precision_data = []
    recall_data = []
    f1_data = []

    for model_name in model_names:
        if model_name in confidences:
            confidence_data.append(
                {
                    "model": model_name,
                    "confidence": confidences.get(model_name, 0) * 100,
                }
            )

        model_metrics = metrics.get(model_name, {})
        if any(
            [
                model_metrics.get("accuracy"),
                model_metrics.get("precision"),
                model_metrics.get("recall"),
                model_metrics.get("f1_score"),
            ]
        ):
            accuracy = model_metrics.get("accuracy", 0)
            precision = model_metrics.get("precision", 0)
            recall = model_metrics.get("recall", 0)
            f1_score = model_metrics.get("f1_score", 0)

            accuracy_data.append(accuracy if isinstance(accuracy, float) else 0)
            precision_data.append(precision if isinstance(precision, float) else 0)
            recall_data.append(recall if isinstance(recall, float) else 0)
            f1_data.append(f1_score if isinstance(f1_score, float) else 0)

    dark_mode = st.session_state.get("ui_dark_mode", False)
    chart_font = "#e8eef7" if dark_mode else "#0f1b22"
    chart_tick = "#a8b4c9" if dark_mode else "#5b6b75"
    chart_grid = "rgba(168, 180, 201, 0.12)" if dark_mode else "rgba(15, 27, 34, 0.12)"
    chart_legend_bg = "rgba(18, 28, 47, 0.45)" if dark_mode else "rgba(234, 240, 247, 0.55)"

    col1, col2 = st.columns(2)

    # Chart 1: Model Confidence Levels
    if confidence_data:
        with col1:
            st.markdown("**🎯 Model Confidence Levels**")
            conf_df = pd.DataFrame(confidence_data)
            fig_conf = go.Figure(
                data=[
                    go.Bar(
                        x=conf_df["model"],
                        y=conf_df["confidence"],
                        marker_color="#6ce5da",
                        text=conf_df["confidence"].apply(lambda x: f"{x:.1f}%"),
                        textposition="auto",
                    )
                ]
            )
            fig_conf.update_layout(
                title="",
                xaxis_title="Algorithm",
                yaxis_title="Confidence (%)",
                height=350,
                showlegend=False,
                hovermode="x unified",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font=dict(color=chart_font),
                xaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
                yaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
            )
            fig_conf.update_yaxes(range=[0, 100])
            st.plotly_chart(
                fig_conf, use_container_width=True, key=f"{key_prefix}_conf"
            )

    # Chart 2: Model Performance Metrics
    if accuracy_data and len(model_names) > 0:
        with col2:
            st.markdown("**📊 Model Performance Metrics**")
            fig_metrics = go.Figure(
                data=[
                    go.Bar(
                        name="Accuracy",
                        x=model_names,
                        y=accuracy_data,
                        marker_color="#2ec4b6",
                    ),
                    go.Bar(
                        name="Precision",
                        x=model_names,
                        y=precision_data,
                        marker_color="#45b7d1",
                    ),
                    go.Bar(
                        name="Recall",
                        x=model_names,
                        y=recall_data,
                        marker_color="#a18cd1",
                    ),
                    go.Bar(
                        name="F1-Score",
                        x=model_names,
                        y=f1_data,
                        marker_color="#ff8a8a",
                    ),
                ]
            )
            fig_metrics.update_layout(
                title="",
                xaxis_title="Algorithm",
                yaxis_title="Score",
                barmode="group",
                height=350,
                hovermode="x unified",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font=dict(color=chart_font),
                xaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
                yaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
                legend=dict(bgcolor=chart_legend_bg, font=dict(color=chart_font)),
            )
            fig_metrics.update_yaxes(range=[0, 1])
            st.plotly_chart(
                fig_metrics, use_container_width=True, key=f"{key_prefix}_metrics"
            )

    # Chart 3: Prediction Time Comparison
    if prediction_times:
        st.markdown("**⏱️ Prediction Time Comparison**")
        time_data = []
        for model_name in model_names:
            if model_name in prediction_times:
                time_data.append(
                    {"model": model_name, "time": prediction_times[model_name]}
                )

        if time_data:
            time_df = pd.DataFrame(time_data)
            fig_time = go.Figure(
                data=[
                    go.Bar(
                        x=time_df["model"],
                        y=time_df["time"],
                        marker_color="#4facfe",
                        text=time_df["time"].apply(lambda x: f"{x:.2f}ms"),
                        textposition="auto",
                    )
                ]
            )
            fig_time.update_layout(
                title="",
                xaxis_title="Algorithm",
                yaxis_title="Time (ms)",
                height=300,
                showlegend=False,
                hovermode="x unified",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font=dict(color=chart_font),
                xaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
                yaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
            )
            st.plotly_chart(
                fig_time, use_container_width=True, key=f"{key_prefix}_time"
            )


def extract_asin_from_url(url):
    """Extract ASIN from Amazon URL"""
    # Pattern: /dp/ASIN or /product/ASIN or ?asin=ASIN
    patterns = [
        r"/dp/([A-Z0-9]{10})",
        r"/d/([A-Z0-9]{10})",
        r"/product/([A-Z0-9]{10})",
        r"[?&]asin=([A-Z0-9]{10})",
        r"/gp/product/([A-Z0-9]{10})",
    ]

    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)

    # Check if URL is already an ASIN
    if re.match(r"^[A-Z0-9]{10}$", url.strip()):
        return url.strip()

    return None


def fetch_amazon_reviews(asin):
    """Fetch product reviews from Amazon using ScraperAPI"""
    try:
        payload = {"api_key": SCRAPER_API_KEY, "asin": asin}

        with st.spinner(f"🔄 Fetching reviews for ASIN: {asin}..."):
            response = requests.get(
                "https://api.scraperapi.com/structured/amazon/product/v1",
                params=payload,
                timeout=60,
            )

        if response.status_code == 200:
            data = response.json()
            return data
        if response.status_code == 404:
            st.error("❌ Product not found on Amazon!")
            return None
        else:
            st.error(f"❌ API Error: Status Code {response.status_code}")
            print(f"API Error: {response.text}")
            return None

    except Exception as e:
        st.error(f"❌ Error fetching data: {str(e)}")
        print(f"Exception: {str(e)}")
        return None


def extract_product_id_from_walmart_url(url):
    """Extract product ID from Walmart URL"""
    # Pattern: /ip/PRODUCT-NAME/PRODUCT_ID or just PRODUCT_ID
    patterns = [
        r"/ip/[^/]+/(\d+)",  # /ip/Product-Name/12345678901
        r"/[^/]*product[^/]*/(\d+)",  # variations
    ]

    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)

    # Check if URL is already a product ID (numeric)
    if re.match(r"^\d+$", url.strip()):
        return url.strip()

    return None


def fetch_walmart_reviews(product_id):
    """Fetch product reviews from Walmart using ScraperAPI"""
    try:
        payload = {"api_key": SCRAPER_API_KEY, "product_id": product_id}

        with st.spinner(f"🔄 Fetching reviews for Product ID: {product_id}..."):
            response = requests.get(
                "https://api.scraperapi.com/structured/walmart/review/v1",
                params=payload,
                timeout=60,
            )

        if response.status_code == 200:
            data = response.json()
            return data
        if response.status_code == 404:
            st.error("❌ Product not found on Walmart!")
            return None
        else:
            st.error(f"❌ API Error: Status Code {response.status_code}")
            print(f"API Error: {response.text}")
            return None

    except Exception as e:
        st.error(f"❌ Error fetching data: {str(e)}")
        print(f"Exception: {str(e)}")
        return None


# ==================== STREAMLIT UI ====================

st.title("Fake Review Detector")
st.markdown("**Detect fake reviews using ML models trained on 1M+ reviews**")
st.markdown("---")

# Load models
models = load_available_models()
metrics = load_model_metrics()

if not models:
    st.error(
        "❌ No models found! Please train models first using `train_model_1M.ipynb`"
    )
    st.stop()

st.success(f"✅ Loaded {len(models)} models: {', '.join(models.keys())}")

# Sidebar
st.sidebar.header("⚙️ Settings")
use_ensemble = st.sidebar.checkbox("🤖 Use Ensemble (Majority Vote)", value=True)
selected_model = st.sidebar.selectbox(
    "📊 Single Model (if not ensemble)", list(models.keys())
)
show_model_details = st.sidebar.checkbox("📈 Show Model Performance", value=False)

if show_model_details and metrics:
    st.sidebar.markdown("---")
    st.sidebar.subheader("📊 Model Metrics")

    # Sort models by accuracy in descending order
    sorted_models = sorted(
        [(name, metrics[name]) for name in models.keys() if name in metrics],
        key=lambda x: x[1].get("accuracy", 0),
        reverse=True,
    )

    for model_name, m in sorted_models:
        st.sidebar.write(f"**{model_name}**")
        st.sidebar.write(f"- Accuracy: {m.get('accuracy', 'N/A')}")
        st.sidebar.write(f"- Precision: {m.get('precision', 'N/A')}")
        st.sidebar.write(f"- F1-Score: {m.get('f1_score', 'N/A')}")

st.sidebar.markdown("---")
st.sidebar.info(
    "💡 **Tip:** Ensemble mode combines multiple models for better accuracy!"
)

# Main tabs
tab1, tab2, tab3, tab4 = st.tabs(
    [
        "✍️ Single Review Analysis",
        "📤 CSV Batch Analysis",
        "🔗 Amazon Product Analysis",
        "🛒 Walmart Product Analysis",
    ]
)

# ==================== TAB 1: SINGLE REVIEW ====================
with tab1:
    st.header("✍️ Analyze a Single Review")

    review_text = st.text_area(
        "Enter review text:", height=150, placeholder="Type or paste a review here..."
    )

    col1, col2 = st.columns([1, 4])
    with col1:
        analyze_btn = st.button("🔍 Analyze Review", type="primary")

    if analyze_btn:
        if not review_text.strip():
            st.warning("⚠️ Please enter a review text!")
        else:
            with st.spinner("🔄 Analyzing review..."):
                if use_ensemble:
                    pred, conf, individual_preds, prediction_times, total_time = (
                        predict_review(review_text, models, ensemble=True)
                    )
                    confidences = {}
                    for model_name in individual_preds.keys():
                        try:
                            prob = models[model_name].predict_proba(
                                [clean_text(review_text)]
                            )[0]
                            confidences[model_name] = float(max(prob))
                        except:
                            try:
                                dfv = models[model_name].decision_function(
                                    [clean_text(review_text)]
                                )
                                confidences[model_name] = float(
                                    1 / (1 + np.exp(-dfv[0]))
                                )
                            except:
                                confidences[model_name] = 0.5
                else:
                    pred, conf, individual_preds, prediction_times, total_time = (
                        predict_review(
                            review_text,
                            {selected_model: models[selected_model]},
                            ensemble=False,
                        )
                    )
                    confidences = {selected_model: conf}

            if pred is not None:
                # Display result
                st.markdown("### 📊 Analysis Result")

                col1, col2, col3 = st.columns(3)

                with col1:
                    if pred == 1:
                        st.success("### ✅ GENUINE")
                    else:
                        st.error("### ❌ FAKE")

                with col2:
                    confidence_display = (
                        f"{conf*100:.1f}%" if conf is not None else "N/A"
                    )
                    st.metric("Confidence", confidence_display)

                with col3:
                    st.metric("Total Prediction Time", f"{total_time:.2f} ms")

                # Individual model predictions metrics table
                if use_ensemble and len(individual_preds) > 1:
                    st.markdown("### 🤖 Detailed Model Predictions")
                    display_metrics_table(
                        individual_preds,
                        confidences,
                        metrics,
                        prediction_times,
                        list(individual_preds.keys()),
                    )

                    # Display graphical representations
                    st.markdown("### 📈 Visual Analytics")
                    display_review_metrics_charts(
                        individual_preds,
                        confidences,
                        metrics,
                        prediction_times,
                        list(individual_preds.keys()),
                        key_prefix="single_review",
                    )

            else:
                st.error("❌ Could not analyze the review!")

# ==================== TAB 2: CSV BATCH ANALYSIS ====================
with tab2:
    st.header("📤 CSV Batch Analysis")
    st.markdown("Upload a CSV file containing multiple reviews for batch analysis")

    # Instructions
    with st.expander("📋 CSV Format Instructions"):
        st.markdown(
            """
        **Required CSV format:**
        - Must have a column with review text
        - Column name can be: `review_text`, `review`, `text`, `text_`, `Review`, `comment`, etc.
        
        **Example CSV:**
        ```csv
        review_text
        "Great product! Love it."
        "Terrible quality, waste of money!!!"
        "Works as expected, good value."
        ```
        
        **Download Sample CSV:**
        """
        )

        # Create sample CSV
        sample_data = pd.DataFrame(
            {
                "review_text": [
                    "I stayed at this hotel last weekend and the staff were very friendly. The room was clean and the breakfast was delicious.",
                    "Best product ever!!!! Everyone must buy this now!!! Changed my life instantly!!!!",
                    "The phone I bought works perfectly. Battery lasts all day, the screen is bright, and delivery was on time.",
                ]
            }
        )
        sample_csv = sample_data.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="📥 Download Sample CSV",
            data=sample_csv,
            file_name="sample_reviews.csv",
            mime="text/csv",
        )

    # File upload
    uploaded_file = st.file_uploader(
        "Choose a CSV file", type=["csv"], help="Upload a CSV file containing reviews"
    )

    if uploaded_file is not None:
        try:
            # Read CSV
            df_upload = pd.read_csv(uploaded_file)

            st.success(f"✅ File uploaded successfully! Found {len(df_upload)} rows.")

            # Detect review column
            possible_columns = [
                "review_text",
                "review",
                "text",
                "text_",
                "Review",
                "comment",
                "Comment",
                "body",
                "Body",
                "content",
                "Content",
            ]
            review_column = None

            for col in possible_columns:
                if col in df_upload.columns:
                    review_column = col
                    break

            # Let user select if auto-detection fails
            if review_column is None:
                st.warning(
                    "⚠️ Could not auto-detect review column. Please select manually:"
                )
                review_column = st.selectbox(
                    "Select the column containing reviews:", df_upload.columns
                )
            else:
                st.info(f"📋 Auto-detected review column: **{review_column}**")
                # Option to change
                change_col = st.checkbox("Change column selection?")
                if change_col:
                    review_column = st.selectbox(
                        "Select the column containing reviews:",
                        df_upload.columns,
                        index=list(df_upload.columns).index(review_column),
                    )

            # Show preview
            st.markdown("### 👀 Preview (First 5 rows)")
            st.dataframe(df_upload.head(), use_container_width=True)

            # Analyze button
            col1, col2 = st.columns([1, 4])
            with col1:
                analyze_csv_btn = st.button(
                    "🚀 Analyze All Reviews", type="primary", key="analyze_csv"
                )

            if analyze_csv_btn:
                if review_column not in df_upload.columns:
                    st.error("❌ Selected column not found in CSV!")
                else:
                    st.markdown("### 🔍 Analyzing Reviews...")

                    progress_bar = st.progress(0)
                    status_text = st.empty()

                    batch_results = []

                    for row_num, (idx, row) in enumerate(df_upload.iterrows(), start=1):
                        review_text = str(row[review_column])

                        if (
                            review_text
                            and not pd.isna(review_text)
                            and review_text.strip()
                        ):
                            (
                                pred,
                                conf,
                                individual_preds,
                                prediction_times,
                                total_time,
                            ) = predict_review(
                                review_text, models, ensemble=use_ensemble
                            )

                            # Collect confidences for each model
                            confidences = {}
                            for model_name in individual_preds.keys():
                                try:
                                    prob = models[model_name].predict_proba(
                                        [clean_text(review_text)]
                                    )[0]
                                    confidences[model_name] = float(max(prob))
                                except:
                                    try:
                                        dfv = models[model_name].decision_function(
                                            [clean_text(review_text)]
                                        )
                                        confidences[model_name] = float(
                                            1 / (1 + np.exp(-dfv[0]))
                                        )
                                    except:
                                        confidences[model_name] = 0.5

                            batch_results.append(
                                {
                                    "Row_Number": row_num,
                                    "Review": (
                                        review_text[:100] + "..."
                                        if len(review_text) > 100
                                        else review_text
                                    ),
                                    "Prediction": "Genuine" if pred == 1 else "Fake",
                                    "Confidence": f"{conf*100:.1f}%" if conf else "N/A",
                                    "Total_Time": f"{total_time:.2f} ms",
                                    "Full_Review": review_text,
                                    "Individual_Predictions": individual_preds,
                                    "Prediction_Times": prediction_times,
                                    "Confidences": confidences,
                                }
                            )
                        else:
                            batch_results.append(
                                {
                                    "Row_Number": row_num,
                                    "Review": "Empty or invalid",
                                    "Prediction": "N/A",
                                    "Confidence": "N/A",
                                    "Full_Review": "",
                                    "Individual_Predictions": {},
                                }
                            )

                        progress_bar.progress(row_num / len(df_upload))
                        status_text.text(
                            f"Analyzed {row_num}/{len(df_upload)} reviews..."
                        )

                    progress_bar.empty()
                    status_text.empty()

                    # Create results DataFrame
                    df_batch_results = pd.DataFrame(batch_results)

                    # Store in session state
                    st.session_state["csv_results"] = df_batch_results

                    # Summary
                    st.markdown("### 📊 Analysis Summary")

                    col1, col2, col3, col4 = st.columns(4)

                    total_analyzed = len(
                        [r for r in batch_results if r["Prediction"] != "N/A"]
                    )
                    genuine_count = sum(
                        1 for r in batch_results if r["Prediction"] == "Genuine"
                    )
                    fake_count = sum(
                        1 for r in batch_results if r["Prediction"] == "Fake"
                    )
                    genuine_pct = (
                        (genuine_count / total_analyzed * 100)
                        if total_analyzed > 0
                        else 0
                    )
                    fake_pct = (
                        (fake_count / total_analyzed * 100) if total_analyzed > 0 else 0
                    )

                    with col1:
                        st.metric("Total Analyzed", total_analyzed)
                    with col2:
                        st.metric("✅ Genuine", f"{genuine_count} ({genuine_pct:.1f}%)")
                    with col3:
                        st.metric("❌ Fake", f"{fake_count} ({fake_pct:.1f}%)")
                    with col4:
                        if genuine_pct >= 70:
                            st.success("🟢 TRUSTWORTHY")
                        elif genuine_pct >= 50:
                            st.warning("🟡 MODERATE")
                        else:
                            st.error("🔴 SUSPICIOUS")

                    # Visualization
                    st.markdown("### 📈 Visualization")

                    fig = go.Figure(
                        data=[
                            go.Bar(
                                x=["Genuine", "Fake"],
                                y=[genuine_count, fake_count],
                                marker_color=["#2ecc71", "#e74c3c"],
                                text=[
                                    f"{genuine_count}<br>({genuine_pct:.1f}%)",
                                    f"{fake_count}<br>({fake_pct:.1f}%)",
                                ],
                                textposition="auto",
                            )
                        ]
                    )

                    dark_mode = st.session_state.get("ui_dark_mode", False)
                    chart_font = "#e8eef7" if dark_mode else "#0f1b22"
                    chart_tick = "#a8b4c9" if dark_mode else "#5b6b75"
                    chart_grid = "rgba(168, 180, 201, 0.12)" if dark_mode else "rgba(15, 27, 34, 0.12)"
                    fig.update_layout(
                        title="Review Distribution",
                        xaxis_title="Review Type",
                        yaxis_title="Count",
                        height=400,
                        paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="rgba(0,0,0,0)",
                        font=dict(color=chart_font),
                        xaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
                        yaxis=dict(gridcolor=chart_grid, tickfont=dict(color=chart_tick)),
                    )

                    st.plotly_chart(fig, use_container_width=True)

                    # Results table
                    st.markdown("### 📋 Detailed Results")

                    # Filter
                    filter_col1, filter_col2 = st.columns(2)
                    with filter_col1:
                        csv_filter = st.selectbox(
                            "Filter by:",
                            ["All", "Genuine Only", "Fake Only"],
                            key="csv_filter",
                        )

                    # Apply filter
                    if csv_filter == "Genuine Only":
                        df_csv_display = df_batch_results[
                            df_batch_results["Prediction"] == "Genuine"
                        ].copy()
                    elif csv_filter == "Fake Only":
                        df_csv_display = df_batch_results[
                            df_batch_results["Prediction"] == "Fake"
                        ].copy()
                    else:
                        df_csv_display = df_batch_results.copy()

                    # Display
                    st.dataframe(
                        df_csv_display[
                            ["Row_Number", "Review", "Prediction", "Confidence"]
                        ],
                        use_container_width=True,
                        hide_index=True,
                    )

                    # Download
                    csv_output = df_batch_results.to_csv(index=False).encode("utf-8")
                    st.download_button(
                        label="📥 Download Analysis Results (CSV)",
                        data=csv_output,
                        file_name="batch_analysis_results.csv",
                        mime="text/csv",
                    )

                    # Individual reviews
                    st.markdown("### 🔎 View Individual Reviews")

                    for idx, row in df_csv_display.iterrows():
                        if row["Prediction"] != "N/A":
                            with st.expander(
                                f"Row {row['Row_Number']}: {'✅' if row['Prediction'] == 'Genuine' else '❌'} {row['Prediction']} ({row['Confidence']})"
                            ):
                                col1, col2, col3 = st.columns(3)
                                with col1:
                                    st.write(
                                        f"**Overall Prediction:** {row['Prediction']}"
                                    )
                                with col2:
                                    st.write(
                                        f"**Ensemble Confidence:** {row['Confidence']}"
                                    )
                                with col3:
                                    st.write(
                                        f"**Prediction Time:** {row.get('Total_Time', 'N/A')}"
                                    )
                                st.markdown("---")

                                st.write(f"**Review:**")
                                st.write(row["Full_Review"])
                                st.markdown("---")

                                # Detailed model metrics table
                                st.write("**📊 Detailed Model Predictions & Metrics:**")

                                if (
                                    "Individual_Predictions" in row
                                    and row["Individual_Predictions"]
                                ):
                                    individual_preds = row["Individual_Predictions"]
                                    prediction_times = row.get("Prediction_Times", {})
                                    confidences = row.get("Confidences", {})
                                    display_metrics_table(
                                        individual_preds,
                                        confidences,
                                        metrics,
                                        prediction_times,
                                        list(individual_preds.keys()),
                                    )

                                    # Display graphical representations
                                    st.markdown("**📈 Visual Analytics:**")
                                    display_review_metrics_charts(
                                        individual_preds,
                                        confidences,
                                        metrics,
                                        prediction_times,
                                        list(individual_preds.keys()),
                                        key_prefix=f"csv_review_{idx}",
                                    )
                                else:
                                    st.write("No individual predictions available.")

        except Exception as e:
            st.error(f"❌ Error processing CSV: {e}")
            st.info("💡 Make sure your CSV has a column with review text.")

# ==================== TAB 3: AMAZON PRODUCT ====================
with tab3:
    st.header("🔗 Analyze Amazon Product Reviews")
    st.markdown("Enter an Amazon product URL or ASIN to analyze all reviews")

    st.info(
        "ℹ️ **Note:** Currently supports Amazon only. For other platforms (Flipkart, Myntra, etc.), use the CSV Batch Analysis tab."
    )

    # Input
    amazon_input = st.text_input(
        "Amazon Product URL or ASIN:",
        placeholder="https://www.amazon.com/dp/B07FTKQ97Q...",
    )

    col1, col2 = st.columns([1, 4])
    with col1:
        fetch_btn = st.button("🚀 Fetch & Analyze", type="primary")

    if fetch_btn:
        if not amazon_input.strip():
            st.warning("⚠️ Please enter a URL or ASIN!")
        else:
            # Extract ASIN
            asin = extract_asin_from_url(amazon_input)

            if not asin:
                st.error("❌ Invalid Amazon URL or ASIN! Please check and try again.")
            else:
                st.info(f"📦 Detected ASIN: **{asin}**")

                # Fetch data
                product_data = fetch_amazon_reviews(asin)

                if product_data and "reviews" in product_data:
                    reviews_list = product_data["reviews"]

                    if not reviews_list:
                        st.warning("⚠️ No reviews found for this product!")
                    else:
                        st.success(f"✅ Found {len(reviews_list)} reviews!")

                        # Product info
                        st.markdown("### 📦 Product Information")
                        col1, col2, col3 = st.columns(3)

                        with col1:
                            st.write(
                                f"**Name:** {product_data.get('name', 'N/A')[:50]}..."
                            )
                        with col2:
                            st.write(
                                f"**Rating:** {product_data.get('average_rating', 'N/A')} ⭐"
                            )
                        with col3:
                            st.write(
                                f"**Total Reviews:** {product_data.get('total_reviews', 'N/A')}"
                            )

                        st.markdown("---")

                        # Analyze reviews
                        st.markdown("### 🔍 Analyzing Reviews...")

                        progress_bar = st.progress(0)
                        status_text = st.empty()

                        results = []

                        for idx, review in enumerate(reviews_list):
                            review_text = review.get("review", "")

                            # Remove "Read more" from scraped review text
                            review_text = re.sub(
                                r"\s*read\s+more\s*$",
                                "",
                                review_text,
                                flags=re.IGNORECASE,
                            )
                            review_text = re.sub(
                                r"\s*\.\.\.\s*read\s+more\s*$",
                                "",
                                review_text,
                                flags=re.IGNORECASE,
                            )
                            review_text = re.sub(
                                r"\s*see\s+more\s*$",
                                "",
                                review_text,
                                flags=re.IGNORECASE,
                            )
                            review_text = review_text.strip()

                            if review_text:
                                (
                                    pred,
                                    conf,
                                    individual_preds,
                                    prediction_times,
                                    total_time,
                                ) = predict_review(
                                    review_text, models, ensemble=use_ensemble
                                )

                                # Collect confidences for each model
                                confidences = {}
                                for model_name in individual_preds.keys():
                                    try:
                                        prob = models[model_name].predict_proba(
                                            [clean_text(review_text)]
                                        )[0]
                                        confidences[model_name] = float(max(prob))
                                    except:
                                        try:
                                            dfv = models[model_name].decision_function(
                                                [clean_text(review_text)]
                                            )
                                            confidences[model_name] = float(
                                                1 / (1 + np.exp(-dfv[0]))
                                            )
                                        except:
                                            confidences[model_name] = 0.5

                                results.append(
                                    {
                                        "Username": review.get("username", "Anonymous"),
                                        "Stars": review.get("stars", "N/A"),
                                        "Date": review.get("date", "N/A"),
                                        "Review": (
                                            review_text[:100] + "..."
                                            if len(review_text) > 100
                                            else review_text
                                        ),
                                        "Prediction": (
                                            "Genuine" if pred == 1 else "Fake"
                                        ),
                                        "Confidence": (
                                            f"{conf*100:.1f}%" if conf else "N/A"
                                        ),
                                        "Total_Time": f"{total_time:.2f} ms",
                                        "Full_Review": review_text,
                                        "Individual_Predictions": individual_preds,
                                        "Prediction_Times": prediction_times,
                                        "Confidences": confidences,
                                    }
                                )

                            progress_bar.progress((idx + 1) / len(reviews_list))
                            status_text.text(
                                f"Analyzed {idx + 1}/{len(reviews_list)} reviews..."
                            )

                        progress_bar.empty()
                        status_text.empty()

                        # Create DataFrame
                        df_results = pd.DataFrame(results)

                        # Store in session state to prevent reset on filter change
                        st.session_state["df_results"] = df_results
                        st.session_state["product_name"] = product_data.get(
                            "name", "N/A"
                        )
                        st.session_state["product_rating"] = product_data.get(
                            "average_rating", "N/A"
                        )
                        st.session_state["total_reviews_count"] = product_data.get(
                            "total_reviews", "N/A"
                        )
                        st.session_state["asin"] = asin

                        # Summary
                        st.markdown("### 📊 Analysis Summary")

                        col1, col2, col3, col4 = st.columns(4)

                        total_reviews = len(df_results)
                        genuine_count = (df_results["Prediction"] == "Genuine").sum()
                        fake_count = (df_results["Prediction"] == "Fake").sum()
                        genuine_pct = (
                            (genuine_count / total_reviews * 100)
                            if total_reviews > 0
                            else 0
                        )
                        fake_pct = (
                            (fake_count / total_reviews * 100)
                            if total_reviews > 0
                            else 0
                        )

                        with col1:
                            st.metric("Total Reviews", total_reviews)
                        with col2:
                            st.metric(
                                "✅ Genuine", f"{genuine_count} ({genuine_pct:.1f}%)"
                            )
                        with col3:
                            st.metric("❌ Fake", f"{fake_count} ({fake_pct:.1f}%)")
                        with col4:
                            if genuine_pct >= 70:
                                st.success("🟢 TRUSTWORTHY")
                            elif genuine_pct >= 50:
                                st.warning("🟡 MODERATE")
                            else:
                                st.error("🔴 SUSPICIOUS")

                        # Visualization
                        st.markdown("### 📈 Visualization")

                        fig = go.Figure(
                            data=[
                                go.Bar(
                                    x=["Genuine", "Fake"],
                                    y=[genuine_count, fake_count],
                                    marker_color=["#2ecc71", "#e74c3c"],
                                    text=[
                                        f"{genuine_count}<br>({genuine_pct:.1f}%)",
                                        f"{fake_count}<br>({fake_pct:.1f}%)",
                                    ],
                                    textposition="auto",
                                )
                            ]
                        )

                        fig.update_layout(
                            title="Review Distribution",
                            xaxis_title="Review Type",
                            yaxis_title="Count",
                            height=400,
                        )

                        st.plotly_chart(fig, use_container_width=True)

                        # Detailed results
                        st.markdown("### 📋 Detailed Results")

# ==================== TAB 4: WALMART PRODUCT ====================
with tab4:
    st.header("🛒 Analyze Walmart Product Reviews")
    st.markdown("Enter a Walmart product URL or Product ID to analyze all reviews")

    st.info(
        "ℹ️ **Note:** Currently supports Walmart. For other platforms (Flipkart, Myntra, etc.), use the CSV Batch Analysis tab."
    )

    # Input
    walmart_input = st.text_input(
        "Walmart Product URL or Product ID:",
        placeholder="https://www.walmart.com/ip/Product-Name/12345678901...",
    )

    col1, col2 = st.columns([1, 4])
    with col1:
        fetch_walmart_btn = st.button(
            "🚀 Fetch & Analyze", type="primary", key="walmart_fetch"
        )

    if fetch_walmart_btn:
        if not walmart_input.strip():
            st.warning("⚠️ Please enter a URL or Product ID!")
        else:
            # Extract Product ID
            product_id = extract_product_id_from_walmart_url(walmart_input)

            if not product_id:
                st.error(
                    "❌ Invalid Walmart URL or Product ID! Please check and try again."
                )
            else:
                st.info(f"📦 Detected Product ID: **{product_id}**")

                # Fetch data
                product_data = fetch_walmart_reviews(product_id)

                if product_data and "reviews" in product_data:
                    reviews_list = product_data["reviews"]

                    if not reviews_list:
                        st.warning("⚠️ No reviews found for this product!")
                    else:
                        st.success(f"✅ Found {len(reviews_list)} reviews!")

                        # Product info
                        st.markdown("### 📦 Product Information")
                        col1, col2, col3 = st.columns(3)

                        with col1:
                            st.write(
                                f"**Name:** {product_data.get('product_name', 'N/A')[:50]}..."
                            )
                        with col2:
                            st.write(
                                f"**Rating:** {product_data.get('rating', 'N/A')} ⭐"
                            )
                        with col3:
                            st.write(
                                f"**Total Reviews:** {product_data.get('review_count', 'N/A')}"
                            )

                        st.markdown("---")

                        # Analyze reviews
                        st.markdown("### 🔍 Analyzing Reviews...")

                        progress_bar = st.progress(0)
                        status_text = st.empty()

                        walmart_results = []

                        for idx, review in enumerate(reviews_list):
                            review_text = review.get("text", "")
                            review_text = review_text.strip()

                            if review_text:
                                (
                                    pred,
                                    conf,
                                    individual_preds,
                                    prediction_times,
                                    total_time,
                                ) = predict_review(
                                    review_text, models, ensemble=use_ensemble
                                )

                                # Collect confidences for each model
                                confidences = {}
                                for model_name in individual_preds.keys():
                                    try:
                                        prob = models[model_name].predict_proba(
                                            [clean_text(review_text)]
                                        )[0]
                                        confidences[model_name] = float(max(prob))
                                    except:
                                        try:
                                            dfv = models[model_name].decision_function(
                                                [clean_text(review_text)]
                                            )
                                            confidences[model_name] = float(
                                                1 / (1 + np.exp(-dfv[0]))
                                            )
                                        except:
                                            confidences[model_name] = 0.5

                                # Extract badges for additional context
                                badges = review.get("badges", [])
                                is_verified = "Verified Purchase" in badges
                                is_incentivized = "Incentivized Review" in badges

                                walmart_results.append(
                                    {
                                        "Author": review.get("author", "Anonymous"),
                                        "Rating": review.get("rating", "N/A"),
                                        "Date": review.get("date_published", "N/A"),
                                        "Review": (
                                            review_text[:100] + "..."
                                            if len(review_text) > 100
                                            else review_text
                                        ),
                                        "Prediction": (
                                            "Genuine" if pred == 1 else "Fake"
                                        ),
                                        "Confidence": (
                                            f"{conf*100:.1f}%" if conf else "N/A"
                                        ),
                                        "Total_Time": f"{total_time:.2f} ms",
                                        "Full_Review": review_text,
                                        "Individual_Predictions": individual_preds,
                                        "Prediction_Times": prediction_times,
                                        "Confidences": confidences,
                                        "Verified_Purchase": is_verified,
                                        "Incentivized": is_incentivized,
                                    }
                                )

                            progress_bar.progress((idx + 1) / len(reviews_list))
                            status_text.text(
                                f"Analyzed {idx + 1}/{len(reviews_list)} reviews..."
                            )

                        progress_bar.empty()
                        status_text.empty()

                        # Create DataFrame
                        df_walmart_results = pd.DataFrame(walmart_results)

                        # Store in session state to prevent reset on filter change
                        st.session_state["df_walmart_results"] = df_walmart_results
                        st.session_state["walmart_product_name"] = product_data.get(
                            "product_name", "N/A"
                        )
                        st.session_state["walmart_product_rating"] = product_data.get(
                            "rating", "N/A"
                        )
                        st.session_state["walmart_review_count"] = product_data.get(
                            "review_count", "N/A"
                        )
                        st.session_state["walmart_product_id"] = product_id

                        # Summary
                        st.markdown("### 📊 Analysis Summary")

                        col1, col2, col3, col4 = st.columns(4)

                        total_reviews = len(df_walmart_results)
                        genuine_count = (
                            df_walmart_results["Prediction"] == "Genuine"
                        ).sum()
                        fake_count = (df_walmart_results["Prediction"] == "Fake").sum()
                        genuine_pct = (
                            (genuine_count / total_reviews * 100)
                            if total_reviews > 0
                            else 0
                        )
                        fake_pct = (
                            (fake_count / total_reviews * 100)
                            if total_reviews > 0
                            else 0
                        )

                        with col1:
                            st.metric("Total Reviews", total_reviews)
                        with col2:
                            st.metric(
                                "✅ Genuine", f"{genuine_count} ({genuine_pct:.1f}%)"
                            )
                        with col3:
                            st.metric("❌ Fake", f"{fake_count} ({fake_pct:.1f}%)")
                        with col4:
                            if genuine_pct >= 70:
                                st.success("🟢 TRUSTWORTHY")
                            elif genuine_pct >= 50:
                                st.warning("🟡 MODERATE")
                            else:
                                st.error("🔴 SUSPICIOUS")

                        # Visualization
                        st.markdown("### 📈 Visualization")

                        fig = go.Figure(
                            data=[
                                go.Bar(
                                    x=["Genuine", "Fake"],
                                    y=[genuine_count, fake_count],
                                    marker_color=["#2ecc71", "#e74c3c"],
                                    text=[
                                        f"{genuine_count}<br>({genuine_pct:.1f}%)",
                                        f"{fake_count}<br>({fake_pct:.1f}%)",
                                    ],
                                    textposition="auto",
                                )
                            ]
                        )

                        fig.update_layout(
                            title="Review Distribution",
                            xaxis_title="Review Type",
                            yaxis_title="Count",
                            height=400,
                        )

                        st.plotly_chart(fig, use_container_width=True)

                        # Detailed results
                        st.markdown("### 📋 Detailed Results")

# Check if we have results in session state (for filter persistence)
if "df_results" in st.session_state and not fetch_btn:
    df_results = st.session_state["df_results"]
    asin = st.session_state.get("asin", "unknown")

    # Show product info from session
    st.markdown("### 📦 Product Information")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.write(f"**Name:** {st.session_state.get('product_name', 'N/A')[:50]}...")
    with col2:
        st.write(f"**Rating:** {st.session_state.get('product_rating', 'N/A')} ⭐")
    with col3:
        st.write(
            f"**Total Reviews:** {st.session_state.get('total_reviews_count', 'N/A')}"
        )

    st.markdown("---")

    # Summary
    st.markdown("### 📊 Analysis Summary")
    col1, col2, col3, col4 = st.columns(4)

    total_reviews = len(df_results)
    genuine_count = (df_results["Prediction"] == "Genuine").sum()
    fake_count = (df_results["Prediction"] == "Fake").sum()
    genuine_pct = (genuine_count / total_reviews * 100) if total_reviews > 0 else 0
    fake_pct = (fake_count / total_reviews * 100) if total_reviews > 0 else 0

    with col1:
        st.metric("Total Reviews", total_reviews)
    with col2:
        st.metric("✅ Genuine", f"{genuine_count} ({genuine_pct:.1f}%)")
    with col3:
        st.metric("❌ Fake", f"{fake_count} ({fake_pct:.1f}%)")
    with col4:
        if genuine_pct >= 70:
            st.success("🟢 TRUSTWORTHY")
        elif genuine_pct >= 50:
            st.warning("🟡 MODERATE")
        else:
            st.error("🔴 SUSPICIOUS")

    # Visualization
    st.markdown("### 📈 Visualization")

    fig = go.Figure(
        data=[
            go.Bar(
                x=["Genuine", "Fake"],
                y=[genuine_count, fake_count],
                marker_color=["#2ecc71", "#e74c3c"],
                text=[
                    f"{genuine_count}<br>({genuine_pct:.1f}%)",
                    f"{fake_count}<br>({fake_pct:.1f}%)",
                ],
                textposition="auto",
            )
        ]
    )

    fig.update_layout(
        title="Review Distribution",
        xaxis_title="Review Type",
        yaxis_title="Count",
        height=400,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(18, 28, 47, 0.45)",
        font=dict(color="#e8eef7"),
        xaxis=dict(gridcolor="rgba(168, 180, 201, 0.12)", tickfont=dict(color="#a8b4c9")),
        yaxis=dict(gridcolor="rgba(168, 180, 201, 0.12)", tickfont=dict(color="#a8b4c9")),
    )

    st.plotly_chart(fig, use_container_width=True)

    # Detailed results
    st.markdown("### 📋 Detailed Results")

    # Filter options
    filter_col1, filter_col2 = st.columns(2)
    with filter_col1:
        filter_type = st.selectbox(
            "Filter by:", ["All", "Genuine Only", "Fake Only"], key="filter_selector"
        )

    # Apply filter
    if filter_type == "Genuine Only":
        df_display = df_results[df_results["Prediction"] == "Genuine"].copy()
    elif filter_type == "Fake Only":
        df_display = df_results[df_results["Prediction"] == "Fake"].copy()
    else:
        df_display = df_results.copy()

    # Display table (without Full_Review and Individual_Predictions)
    st.dataframe(
        df_display[
            [
                "Username",
                "Stars",
                "Date",
                "Review",
                "Prediction",
                "Confidence",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

    # Download button
    csv = df_results.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="📥 Download Full Analysis (CSV)",
        data=csv,
        file_name=f"amazon_reviews_analysis_{asin}.csv",
        mime="text/csv",
    )

    # Show individual reviews with model predictions
    st.markdown("### 🔎 View Individual Reviews")

    for idx, row in df_display.iterrows():
        with st.expander(
            f"{'✅' if row['Prediction'] == 'Genuine' else '❌'} {row['Username']} - {row['Stars']} ⭐ ({row['Date']})"
        ):
            # Overall prediction
            st.write(f"**Overall Prediction:** {row['Prediction']}")
            st.write(f"**Ensemble Confidence:** {row['Confidence']}")
            st.markdown("---")

            # Full review
            st.write(f"**Review:**")
            st.write(row["Full_Review"])
            st.markdown("---")

            # Detailed model metrics table
            st.write("**📊 Detailed Model Predictions & Metrics:**")

            if "Individual_Predictions" in row and row["Individual_Predictions"]:
                individual_preds = row["Individual_Predictions"]
                prediction_times = row.get("Prediction_Times", {})
                confidences = row.get("Confidences", {})
                display_metrics_table(
                    individual_preds,
                    confidences,
                    metrics,
                    prediction_times,
                    list(individual_preds.keys()),
                )

                # Display graphical representations
                st.markdown("**📈 Visual Analytics:**")
                display_review_metrics_charts(
                    individual_preds,
                    confidences,
                    metrics,
                    prediction_times,
                    list(individual_preds.keys()),
                    key_prefix=f"amazon_review_{idx}",
                )
            else:
                st.write("No individual predictions available.")

# Check if we have Walmart results in session state
if "df_walmart_results" in st.session_state and not fetch_walmart_btn:
    df_walmart_results = st.session_state["df_walmart_results"]
    product_id = st.session_state.get("walmart_product_id", "unknown")

    # Show product info from session
    st.markdown("### 📦 Product Information")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.write(
            f"**Name:** {st.session_state.get('walmart_product_name', 'N/A')[:50]}..."
        )
    with col2:
        st.write(
            f"**Rating:** {st.session_state.get('walmart_product_rating', 'N/A')} ⭐"
        )
    with col3:
        st.write(
            f"**Total Reviews:** {st.session_state.get('walmart_review_count', 'N/A')}"
        )

    st.markdown("---")

    # Summary
    st.markdown("### 📊 Analysis Summary")
    col1, col2, col3, col4 = st.columns(4)

    total_reviews = len(df_walmart_results)
    genuine_count = (df_walmart_results["Prediction"] == "Genuine").sum()
    fake_count = (df_walmart_results["Prediction"] == "Fake").sum()
    genuine_pct = (genuine_count / total_reviews * 100) if total_reviews > 0 else 0
    fake_pct = (fake_count / total_reviews * 100) if total_reviews > 0 else 0

    with col1:
        st.metric("Total Reviews", total_reviews)
    with col2:
        st.metric("✅ Genuine", f"{genuine_count} ({genuine_pct:.1f}%)")
    with col3:
        st.metric("❌ Fake", f"{fake_count} ({fake_pct:.1f}%)")
    with col4:
        if genuine_pct >= 70:
            st.success("🟢 TRUSTWORTHY")
        elif genuine_pct >= 50:
            st.warning("🟡 MODERATE")
        else:
            st.error("🔴 SUSPICIOUS")

    # Visualization
    st.markdown("### 📈 Visualization")

    fig = go.Figure(
        data=[
            go.Bar(
                x=["Genuine", "Fake"],
                y=[genuine_count, fake_count],
                marker_color=["#2ecc71", "#e74c3c"],
                text=[
                    f"{genuine_count}<br>({genuine_pct:.1f}%)",
                    f"{fake_count}<br>({fake_pct:.1f}%)",
                ],
                textposition="auto",
            )
        ]
    )

    fig.update_layout(
        title="Review Distribution",
        xaxis_title="Review Type",
        yaxis_title="Count",
        height=400,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(18, 28, 47, 0.45)",
        font=dict(color="#e8eef7"),
        xaxis=dict(gridcolor="rgba(168, 180, 201, 0.12)", tickfont=dict(color="#a8b4c9")),
        yaxis=dict(gridcolor="rgba(168, 180, 201, 0.12)", tickfont=dict(color="#a8b4c9")),
    )

    st.plotly_chart(fig, use_container_width=True)

    # Detailed results
    st.markdown("### 📋 Detailed Results")

    # Filter options
    filter_col1, filter_col2 = st.columns(2)
    with filter_col1:
        walmart_filter = st.selectbox(
            "Filter by:",
            ["All", "Genuine Only", "Fake Only"],
            key="walmart_filter_selector",
        )

    # Apply filter
    if walmart_filter == "Genuine Only":
        df_walmart_display = df_walmart_results[
            df_walmart_results["Prediction"] == "Genuine"
        ].copy()
    elif walmart_filter == "Fake Only":
        df_walmart_display = df_walmart_results[
            df_walmart_results["Prediction"] == "Fake"
        ].copy()
    else:
        df_walmart_display = df_walmart_results.copy()

    # Display table
    st.dataframe(
        df_walmart_display[
            [
                "Author",
                "Rating",
                "Date",
                "Review",
                "Prediction",
                "Confidence",
                "Verified_Purchase",
                "Incentivized",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

    # Download button
    csv = df_walmart_results.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="📥 Download Full Analysis (CSV)",
        data=csv,
        file_name=f"walmart_reviews_analysis_{product_id}.csv",
        mime="text/csv",
    )

    # Show individual reviews with model predictions
    st.markdown("### 🔎 View Individual Reviews")

    for idx, row in df_walmart_display.iterrows():
        purchase_status = (
            "✅ Verified Purchase" if row.get("Verified_Purchase") else "❌ Unverified"
        )
        incentivized_status = "⭐ Incentivized" if row.get("Incentivized") else ""

        with st.expander(
            f"{'✅' if row['Prediction'] == 'Genuine' else '❌'} {row['Author']} - {row['Rating']} ⭐ ({row['Date']}) {purchase_status}"
        ):
            col1, col2, col3 = st.columns(3)
            with col1:
                st.write(f"**Overall Prediction:** {row['Prediction']}")
            with col2:
                st.write(f"**Ensemble Confidence:** {row['Confidence']}")
            with col3:
                st.write(f"**Prediction Time:** {row.get('Total_Time', 'N/A')}")
            st.markdown("---")

            st.write(f"**Review:**")
            st.write(row["Full_Review"])
            st.markdown("---")

            # Detailed model metrics table
            st.write("**📊 Detailed Model Predictions & Metrics:**")

            if "Individual_Predictions" in row and row["Individual_Predictions"]:
                individual_preds = row["Individual_Predictions"]
                prediction_times = row.get("Prediction_Times", {})
                confidences = row.get("Confidences", {})
                display_metrics_table(
                    individual_preds,
                    confidences,
                    metrics,
                    prediction_times,
                    list(individual_preds.keys()),
                )

                # Display graphical representations
                st.markdown("**📈 Visual Analytics:**")
                display_review_metrics_charts(
                    individual_preds,
                    confidences,
                    metrics,
                    prediction_times,
                    list(individual_preds.keys()),
                    key_prefix=f"walmart_review_{idx}",
                )
            else:
                st.write("No individual predictions available.")

# Footer
st.markdown("---")
st.markdown(
    """
<div style='text-align: center; color: gray;'>
    <p>🎓 Powered by Machine Learning | Trained on 1M+ Reviews</p>
    <p>Supports: Amazon, Walmart, CSV Batch Analysis & Single Review Detection</p>
</div>
""",
    unsafe_allow_html=True,
)
