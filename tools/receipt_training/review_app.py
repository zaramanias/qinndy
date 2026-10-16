"""Development-only Streamlit receipt review. Importing does not start a server."""
import argparse
import sys
from pathlib import Path

# Streamlit executes this file as a script, with its directory on sys.path.
if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.receipt_training import review, store
from tools.receipt_training.evaluation_contracts import FIELDS


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Local receipt-level GOLD review')
    parser.add_argument('--dataset-root', required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--reviewer')
    parser.add_argument('--split-id')
    args = parser.parse_args(argv)
    store.validate_run_id(args.run_id)
    return args


def render_case(st, dataset_root, case, form_key):
    photo, ocr, edit = st.columns([1, 1, 1])
    with photo:
        st.subheader('PHOTO')
        st.image(store.load_processed_image_bytes(dataset_root, case.address.receipt_id,
                 case.address.engine, case.address.snapshot_id), width='stretch')
        st.caption('OCR input image')
        with st.expander('SOURCE information'):
            st.write(case.source.original_filename)
            st.code(case.source.source_image_sha256)
    with ocr:
        st.subheader('OCR')
        st.text_area('Frozen OCR raw text', case.snapshot.ocr.raw_text, height=550,
                     disabled=True, key=form_key + ':ocr')
        with st.expander('OCR lines'):
            st.dataframe([dict(order=l.order, text=l.text, confidence=l.confidence)
                          for l in case.snapshot.ocr.lines], hide_index=True)
    with edit:
        st.subheader('REVIEW')
        if case.prediction is not None:
            st.write('Baseline prediction')
            st.json(case.prediction.prediction.model_dump(mode='json'))
        if case.gold:
            st.caption(f'Latest GOLD revision: {case.gold.gold_revision}')
        initial = review.initial_fields(case)
        warning = review.category_warning(initial)
        if warning:
            st.warning(warning)
        fields = {}
        for field in FIELDS:
            state = st.radio(field.title() + ' state', ['VALUE', 'UNKNOWN'], horizontal=True,
                index=0 if initial[field]['state'] == 'value' else 1, key=form_key + ':' + field + ':state')
            if field == 'category':
                options = review.category_options()
                category = initial[field]['value']
                value = st.selectbox('Category', options, index=options.index(category) if category in options else None,
                    placeholder='Select category', disabled=state == 'UNKNOWN', key=form_key + ':category:value')
            else:
                value = st.text_input(field.title(), value=initial[field]['value'] or '',
                    disabled=state == 'UNKNOWN', key=form_key + ':' + field + ':value')
            fields[field] = dict(state=state.lower(), value=value if state == 'VALUE' else None)
        return fields


def main(argv=None):
    import streamlit as st
    st.set_page_config(page_title='Receipt GOLD review', layout='wide')
    try:
        args = parse_args(argv)
        cases = review.load_review_run(args.dataset_root, args.run_id, args.split_id)
    except (ValueError, OSError) as exc:
        st.error(str(exc))
        st.stop()
    st.title('Receipt GOLD review')
    counts = review.progress(cases)
    st.write(f"Selected in run: {counts['selected']} · Fully reviewed: {counts['reviewed']} · "
             f"Incomplete GOLD: {counts['incomplete']} · Unreviewed: {counts['unreviewed']}")
    filter_name = st.sidebar.radio('Queue', ['Unreviewed', 'Reviewed', 'All'])
    split_filter = st.sidebar.radio('Split', ['Development', 'Holdout', 'All']) if args.split_id else 'All'
    if not args.split_id:
        st.warning('Legacy mode without split policy. Use --split-id for mass annotation.')
    reviewer = st.sidebar.text_input('Reviewer (optional)', value=args.reviewer or '') or None
    context = (str(Path(args.dataset_root).expanduser().resolve()), args.run_id, args.split_id, filter_name, split_filter)
    visible = review.queue(cases, filter_name, split_filter)
    if st.session_state.get('review_context') != context:
        st.session_state.review_context = context
        st.session_state.cursor = review.next_address(visible)
        st.session_state.form_visit = 0
    current = st.session_state.cursor
    if current is not None and not any(c.address == current for c in visible):
        current = st.session_state.cursor = review.next_address(visible)
    if 'notice' in st.session_state:
        st.info(st.session_state.pop('notice'))
    if current is None:
        if counts['reviewed'] == counts['selected']:
            st.success(f"Review complete — {counts['reviewed']} / {counts['selected']} reviewed")
        else:
            st.info('End of queue. Skipped/incomplete receipts remain available.')
        if visible and st.button('Return to first receipt'):
            st.session_state.cursor = review.next_address(visible)
            st.session_state.form_visit += 1
            st.rerun()
        return
    case = next(c for c in visible if c.address == current)
    index = next(i for i, c in enumerate(cases) if c.address == current)
    st.info('Split: HOLDOUT — blind review' if case.split == 'holdout' else 'Split: DEVELOPMENT')
    st.subheader(f'Receipt {index + 1} / {len(cases)}')
    st.caption(f"Reviewed: {counts['reviewed']} · Remaining: {counts['selected'] - counts['reviewed']}")
    st.caption(f'receipt_id: {current.receipt_id} · engine: {current.engine} · snapshot: {current.snapshot_id[:20]}…')
    key = f'{context}:{current}:{case.gold.gold_revision if case.gold else 0}:{st.session_state.form_visit}'
    try:
        fields = render_case(st, args.dataset_root, case, key)
    except (ValueError, OSError) as exc:
        st.error(str(exc))
        st.stop()
    def navigate(address):
        st.session_state.cursor = address
        st.session_state.form_visit += 1
        st.rerun()
    accept, save, previous, skip = st.columns([2, 2, 1, 2])
    action = None
    if case.split == 'development' and accept.button('Accept prediction & Next', type='primary', disabled=not review.can_accept_prediction(case)):
        action = review.prediction_fields(case.prediction.prediction)
    if save.button('Save corrections & Next'):
        action = fields
    if action is not None:
        try:
            gold, changed = review.save_review(args.dataset_root, args.run_id, current, action, reviewer)
        except (ValueError, OSError) as exc:
            st.error(str(exc))
        else:
            st.session_state.notice = f'Saved GOLD revision {gold.gold_revision}' if changed else 'No GOLD changes'
            navigate(review.next_address(visible, current))
    position = next(i for i, c in enumerate(visible) if c.address == current)
    if previous.button('Previous', disabled=position == 0):
        navigate(visible[position - 1].address)
    if skip.button('Skip / Next without saving'):
        navigate(review.next_address(visible, current))


if __name__ == '__main__':
    main()
