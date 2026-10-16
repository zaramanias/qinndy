from pathlib import Path
import streamlit as st
from i18n import tr, language


@st.dialog('Privacy · Privacidad · Конфиденциальность', width='large')
def show_cookie_policy():
    files = ('PRIVACY_POLICY.md', 'COOKIE_POLICY.md') if language() == 'ru' else (f'POLICIES.{language()}.md',)
    for index, filename in enumerate(files):
        if index:
            st.divider()
        st.markdown(Path(__file__).with_name(filename).read_text(encoding='utf-8'))
    if st.button(tr('Изменить выбор cookie'), key='change_cookie_choice'):
        st.session_state['show_cookie_choices'] = True
        st.rerun()
