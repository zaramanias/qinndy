"""Small development-only store CLI; explicit dataset root on every command."""
import argparse
import json
from .store import init_dataset, import_images, list_receipts, validate_dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description='qinndy receipt dataset store (offline receipt parsing; no OCR)')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'import-images', 'status', 'validate'):
        command = commands.add_parser(name)
        command.add_argument('--dataset-root', required=True)
        if name == 'import-images': command.add_argument('paths', nargs='+')
    for name in ('init-split', 'split-status'):
        command = commands.add_parser(name)
        command.add_argument('--dataset-root', required=True)
        command.add_argument('--split-id', required=True)
        if name == 'init-split':
            command.add_argument('--holdout-percent', type=int, required=True)
            command.add_argument('--seed')
            command.add_argument('--force-development', nargs='*', default=[])
    command = commands.add_parser('import-mobile-bundle')
    command.add_argument('--dataset-root', required=True)
    command.add_argument('bundle')
    command = commands.add_parser('parse-one')
    for name in ('dataset-root', 'receipt-id', 'engine', 'snapshot-id'):
        command.add_argument('--' + name, required=True)
    for name in ('run-id', 'fallback-date', 'language', 'country'):
        command.add_argument('--' + name)
    for name in ('make-parse-selection', 'parse-batch', 'run-status', 'make-eval-selection'):
        command = commands.add_parser(name)
        command.add_argument('--dataset-root', required=True)
        if name == 'make-parse-selection':
            command.add_argument('--engine', required=True, choices=('apple-vision', 'ml-kit'))
            command.add_argument('--output', required=True)
        else:
            command.add_argument('--run-id', required=True)
        if name == 'make-eval-selection':
            command.add_argument('--output', required=True)
            command.add_argument('--split-id')
            command.add_argument('--split', choices=('development', 'holdout'))
        if name == 'parse-batch':
            command.add_argument('--selection', required=True)
            for option in ('fallback-date', 'language', 'country'):
                command.add_argument('--' + option)
    for name in ('evaluate', 'compare'):
        command = commands.add_parser(name)
        command.add_argument('--dataset-root', required=True)
        command.add_argument('--selection', required=True)
        if name == 'evaluate':
            command.add_argument('--run-id', required=True)
            command.add_argument('--evaluation-id')
        else:
            command.add_argument('--before-run', required=True)
            command.add_argument('--after-run', required=True)
            command.add_argument('--mode', required=True, choices=('parser_ab', 'ocr_ab'))
            command.add_argument('--comparison-id')
    args = parser.parse_args(argv)
    try:
        if args.command == 'init-split':
            from .splits import init_split_policy
            policy = init_split_policy(args.dataset_root, args.split_id, args.holdout_percent, args.force_development, args.seed)
            print(json.dumps(policy.model_dump(mode='json'), indent=2))
        elif args.command == 'split-status':
            from .splits import list_receipts_by_split
            rows = list_receipts_by_split(args.dataset_root, args.split_id)
            print(json.dumps(dict(split_id=args.split_id, development=sum(r['split'] == 'development' for r in rows),
                holdout=sum(r['split'] == 'holdout' for r in rows), total=len(rows), receipts=rows), indent=2))
        elif args.command == 'init':
            print('initialized:', init_dataset(args.dataset_root).dataset_id)
        elif args.command == 'import-images':
            for result in import_images(args.dataset_root, args.paths):
                print(f'{"duplicate" if result.duplicate else "imported"}: {result.receipt_id} {result.original_filename}')
        elif args.command == 'import-mobile-bundle':
            from .bundle import import_mobile_ocr_bundle
            print(json.dumps(import_mobile_ocr_bundle(args.dataset_root, args.bundle), ensure_ascii=False, indent=2))
        elif args.command == 'make-parse-selection':
            from pathlib import Path
            from .batch import make_parse_selection
            from .store import _write_once, _bytes
            selection, missing = make_parse_selection(args.dataset_root, args.engine)
            output = Path(args.output).expanduser().absolute()
            _write_once(output.parent.resolve() / output.name, _bytes(selection)[1])
            print(json.dumps(dict(selected=len(selection.cases), missing=missing,
                                 output=args.output), indent=2))
        elif args.command == 'make-eval-selection':
            from .review import make_eval_selection
            selection = make_eval_selection(args.dataset_root, args.run_id, args.output, args.split_id, args.split)
            print(json.dumps(dict(selected=len(selection.cases), output=args.output), indent=2))
        elif args.command == 'run-status':
            from .batch import run_status
            print(json.dumps(run_status(args.dataset_root, args.run_id), indent=2))
        elif args.command == 'parse-batch':
            from pathlib import Path
            from .batch import run_batch
            from .batch_contracts import BatchParseSelection
            from receipt_models import ReceiptContext
            selection = BatchParseSelection.model_validate_json(Path(args.selection).read_bytes())
            requested = (ReceiptContext(args.language, args.country)
                         if args.language is not None or args.country is not None else None)
            result = run_batch(args.dataset_root, selection, run_id=args.run_id,
                               requested_context=requested, fallback_date=args.fallback_date)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 1 if result['failed'] else 0
        elif args.command == 'status':
            receipts = list_receipts(args.dataset_root)
            print(json.dumps(dict(receipts=len(receipts), source_images=len(receipts),
                apple_ocr_snapshots=sum(r['ocr_snapshot_counts']['apple-vision'] for r in receipts),
                ml_kit_ocr_snapshots=sum(r['ocr_snapshot_counts']['ml-kit'] for r in receipts),
                gold_revisions=sum(r['gold_revision_count'] for r in receipts),
                receipts_with_any_gold=sum(r['gold_revision_count'] > 0 for r in receipts)), indent=2))
        elif args.command in ('evaluate', 'compare'):
            from pathlib import Path
            from .evaluator import evaluate_run, compare_runs
            selection = json.loads(Path(args.selection).read_text(encoding='utf-8'))
            if args.command == 'evaluate':
                result = evaluate_run(args.dataset_root, args.run_id, selection, evaluation_id=args.evaluation_id)
            else:
                result = compare_runs(args.dataset_root, args.before_run, args.after_run, selection,
                                      args.mode, comparison_id=args.comparison_id)
            print(json.dumps(result.model_dump(mode='json'), ensure_ascii=False, indent=2))
        elif args.command == 'parse-one':
            from .runner import run_receipt_parser
            from receipt_models import ReceiptContext
            requested = (ReceiptContext(args.language, args.country)
                         if args.language is not None or args.country is not None else None)
            artifact = run_receipt_parser(args.dataset_root, args.receipt_id,
                engine=args.engine, snapshot_id=args.snapshot_id, run_id=args.run_id,
                requested_context=requested, fallback_date=args.fallback_date)
            print(json.dumps(dict(run_id=artifact.run.run_id, receipt_id=artifact.receipt_id,
                engine=args.engine, snapshot_id=artifact.ocr_snapshot_id,
                **artifact.prediction.model_dump(mode='json'), prediction='stored'), ensure_ascii=False, indent=2))
        else:
            report = validate_dataset(args.dataset_root)
            print(json.dumps(dict(valid=report.valid, receipts=report.receipts, errors=report.errors), indent=2))
            return 0 if report.valid else 1
        return 0
    except (ValueError, OSError) as exc:
        print(f'error: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
