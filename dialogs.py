"""Local Drafts and Copy History dialogs for DAT Offer Builder."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
)

from storage import DraftStore, HistoryStore
from ui_components import DARK, LIGHT, icon


def open_drafts_dialog(
    parent,
    draft_store: DraftStore,
    *,
    dark: bool,
    reference: str = "",
    current_draft_id: str | None = None,
) -> tuple[dict | None, bool]:
    """Show saved local drafts with live filtering, open, and delete."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Local drafts")
    dialog.resize(620, 460)
    layout = QVBoxLayout(dialog)

    heading = QLabel(f"Drafts matching {reference}" if reference else "Saved on this PC")
    heading.setObjectName("panelTitle")
    layout.addWidget(heading)
    sub = QLabel("Opening a draft replaces the current working record.")
    sub.setObjectName("small")
    sub.setWordWrap(True)
    layout.addWidget(sub)

    search = QLineEdit()
    search.setPlaceholderText("Filter by city, commodity, or reference ID…")
    search.setClearButtonEnabled(True)
    layout.addWidget(search)

    items = QListWidget()
    layout.addWidget(items, 1)

    empty_label = QLabel("No saved drafts yet. Use Save draft in the main window.")
    empty_label.setObjectName("muted")
    layout.addWidget(empty_label)

    records = draft_store.list_records(reference=reference, exclude_id=current_draft_id)
    deleted_current = False

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
    delete_btn = buttons.addButton("Delete", QDialogButtonBox.ButtonRole.DestructiveRole)
    delete_btn.setIcon(icon("trash", DARK["warning"] if dark else LIGHT["warning"]))
    open_btn = buttons.button(QDialogButtonBox.StandardButton.Open)

    def populate_list():
        query = search.text().strip().casefold()
        items.clear()
        for path, data in records:
            f = data["fields"]
            haystack = " ".join(
                str(f.get(k, "")) for k in ("pu_location", "del_location", "commodity", "reference_id", "rate")
            ).casefold()
            if query and query not in haystack:
                continue
            ref_text = f"  ·  Ref {f['reference_id']}" if f.get("reference_id") else ""
            com_text = f"  ·  {f['commodity']}" if f.get("commodity") else ""
            item = QListWidgetItem(
                f"{f.get('pu_location') or 'Pickup missing'} → {f.get('del_location') or 'Delivery missing'}{ref_text}\n"
                f"{data.get('saved_at', '')}  ·  Rate {f.get('rate') or '___'}{com_text}"
            )
            item.setData(Qt.ItemDataRole.UserRole, (path, data))
            items.addItem(item)
        has_items = items.count() > 0
        if not records:
            empty_label.setText("No saved drafts yet. Use Save draft in the main window.")
            empty_label.setVisible(True)
        elif not has_items:
            empty_label.setText("No drafts match your search.")
            empty_label.setVisible(True)
        else:
            empty_label.setVisible(False)
        open_btn.setEnabled(has_items)
        delete_btn.setEnabled(has_items)
        if has_items:
            items.setCurrentRow(0)

    def delete_selected():
        nonlocal deleted_current
        current = items.currentItem()
        if not current:
            return
        path, data = current.data(Qt.ItemDataRole.UserRole)
        answer = QMessageBox.question(
            dialog,
            "Delete draft?",
            "Delete this saved draft permanently from this PC?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not draft_store.delete(path):
            return
        records[:] = [(p, d) for p, d in records if p != path]
        if current_draft_id and data.get("id") == current_draft_id:
            deleted_current = True
        populate_list()

    search.textChanged.connect(lambda _: populate_list())
    delete_btn.clicked.connect(delete_selected)
    items.currentItemChanged.connect(
        lambda cur, _: (open_btn.setEnabled(cur is not None), delete_btn.setEnabled(cur is not None))
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    items.itemDoubleClicked.connect(lambda _: dialog.accept())
    layout.addWidget(buttons)
    populate_list()

    if dialog.exec() == QDialog.DialogCode.Accepted and items.currentItem():
        _, selected = items.currentItem().data(Qt.ItemDataRole.UserRole)
        return selected, deleted_current
    return None, deleted_current


def open_history_dialog(
    parent,
    history_store: HistoryStore,
    *,
    dark: bool,
    on_recopy,
) -> dict | None:
    """Show copied-offer history with search, 1-click re-copy, re-open, CSV export, and clear."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Copied offer history")
    dialog.resize(660, 480)
    layout = QVBoxLayout(dialog)

    heading = QLabel("Copied offers on this PC")
    heading.setObjectName("panelTitle")
    layout.addWidget(heading)
    sub = QLabel("Re-copy any previous offer, open it in Review, or export your log to CSV.")
    sub.setObjectName("small")
    sub.setWordWrap(True)
    layout.addWidget(sub)

    search = QLineEdit()
    search.setPlaceholderText("Filter by city, commodity, rate, or reference ID…")
    search.setClearButtonEnabled(True)
    layout.addWidget(search)

    items = QListWidget()
    layout.addWidget(items, 1)

    empty_label = QLabel("No copied offers recorded yet. Use Review & copy to log offers here.")
    empty_label.setObjectName("muted")
    layout.addWidget(empty_label)

    info_label = QLabel("")
    info_label.setObjectName("small")
    info_label.hide()
    layout.addWidget(info_label)

    entries = history_store.list_entries()

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    recopy_btn = buttons.addButton("Re-copy", QDialogButtonBox.ButtonRole.ActionRole)
    recopy_btn.setIcon(icon("copy", DARK["text"] if dark else LIGHT["text"]))
    open_btn = buttons.addButton("Open in Review", QDialogButtonBox.ButtonRole.AcceptRole)
    export_btn = buttons.addButton("Export CSV", QDialogButtonBox.ButtonRole.ActionRole)
    clear_btn = buttons.addButton("Clear", QDialogButtonBox.ButtonRole.DestructiveRole)
    clear_btn.setIcon(icon("trash", DARK["warning"] if dark else LIGHT["warning"]))

    def populate_list():
        query = search.text().strip().casefold()
        items.clear()
        for entry in entries:
            f = entry.get("fields", {})
            haystack = " ".join(
                str(f.get(k, "")) for k in ("pu_location", "del_location", "commodity", "reference_id", "rate", "max_rate")
            ).casefold()
            if query and query not in haystack:
                continue
            ref_text = f"  ·  Ref {f['reference_id']}" if f.get("reference_id") else ""
            com_text = f"  ·  {f['commodity']}" if f.get("commodity") else ""
            rate_txt = f"${f['rate']}" if f.get("rate") else "___"
            max_txt = f" / Max ${f['max_rate']}" if f.get("max_rate") else ""
            item = QListWidgetItem(
                f"{f.get('pu_location') or 'Pickup missing'} → {f.get('del_location') or 'Delivery missing'}{ref_text}\n"
                f"{entry.get('copied_at', '')}  ·  Rate {rate_txt}{max_txt}{com_text}"
            )
            item.setData(Qt.ItemDataRole.UserRole, entry)
            items.addItem(item)
        has_items = items.count() > 0
        if not entries:
            empty_label.setText("No copied offers recorded yet. Use Review & copy to log offers here.")
            empty_label.setVisible(True)
        elif not has_items:
            empty_label.setText("No copied offers match your search.")
            empty_label.setVisible(True)
        else:
            empty_label.setVisible(False)
        recopy_btn.setEnabled(has_items)
        open_btn.setEnabled(has_items)
        export_btn.setEnabled(bool(entries))
        clear_btn.setEnabled(bool(entries))
        if has_items:
            items.setCurrentRow(0)

    def recopy_selected():
        current = items.currentItem()
        if not current:
            return
        entry = current.data(Qt.ItemDataRole.UserRole)
        on_recopy(entry["offer_text"])
        info_label.setText("Offer copied back to clipboard.")
        info_label.show()

    def export_csv():
        path, _ = QFileDialog.getSaveFileName(
            dialog, "Export Copy History", "DAT-Offer-History.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        try:
            history_store.export_csv(entries, Path(path))
            info_label.setText(f"Exported {len(entries)} offer(s) to CSV.")
            info_label.show()
        except OSError:
            info_label.setText("Could not export CSV. Check write permissions for that folder.")
            info_label.show()

    def clear_history():
        answer = QMessageBox.question(
            dialog,
            "Clear copy history?",
            "Clear all copied offer history from this PC?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not history_store.clear():
            info_label.setText("Could not clear history. Check folder permissions and retry.")
            info_label.show()
            return
        entries.clear()
        info_label.hide()
        populate_list()

    search.textChanged.connect(lambda _: populate_list())
    recopy_btn.clicked.connect(recopy_selected)
    export_btn.clicked.connect(export_csv)
    clear_btn.clicked.connect(clear_history)
    items.currentItemChanged.connect(
        lambda cur, _: (recopy_btn.setEnabled(cur is not None), open_btn.setEnabled(cur is not None))
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    items.itemDoubleClicked.connect(lambda _: dialog.accept())
    layout.addWidget(buttons)
    populate_list()

    if dialog.exec() == QDialog.DialogCode.Accepted and items.currentItem():
        return items.currentItem().data(Qt.ItemDataRole.UserRole)
    return None
