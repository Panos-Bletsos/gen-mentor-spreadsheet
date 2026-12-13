import httpx
import streamlit as st

from utils.request_api import participant_headers

def request_backend(api_endpoint, data):
    response = httpx.post(api_endpoint, json=data, timeout=360, headers=participant_headers())
    if response.status_code == 200:
        return response.json()
    else:
        st.write("Failed to fetch data. Status code:", response.status_code)
