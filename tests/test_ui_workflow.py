"""Behavioral GUI checks with isolated data and a fake clipboard, no real OCR."""
import json
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from PySide6.QtGui import QImage, QColor
from main import MainWindow


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app,tmp_path,monkeypatch):
    w=MainWindow(data_dir=tmp_path)
    monkeypatch.setattr(w.controller,'start',lambda *a,**kw:None)
    yield w
    w.close()


def filled():
    return dict(pu_location='Ashville, OH',del_location='Charlotte, NC',pu_day='Monday',del_day='Tuesday',
                pu_time='8AM to 2PM',del_time='8AM',weight='10,000',commodity='General Freight',
                deadhead='17',miles='420',rate='1400',max_rate='1500')


def test_new_image_resets_max_and_old_offer_even_if_scan_fails(window):
    window.populate(filled())
    assert '$1500' in window.offer.toPlainText()
    image=QImage(150,80,QImage.Format.Format_RGB32); image.fill(QColor('white'))
    window.load_image(image,'next.png')
    window.on_scan_failed('test failure')
    assert not any(window.fields().values())
    assert 'Ashville' not in window.offer.toPlainText()
    assert not window.copy_button.isEnabled()


def test_edits_refresh_preview_and_copy_current_value(window,monkeypatch):
    window.populate(filled())
    window.entries['rate'].setText('2400'); window.field_edited('rate')
    assert '$2400' in window.offer.toPlainText()
    copied=[]
    class Clipboard:
        def setText(self,text):copied.append(text)
    monkeypatch.setattr(QApplication,'clipboard',lambda:Clipboard())
    window.review_and_copy()
    assert len(copied)==1 and '$2400' in copied[0]
    assert '\nCommodity: General Freight\n' in copied[0]


@pytest.mark.parametrize('pickup,delivery', [('today', 'TOMORROW'), ('Tomorrow', 'Today')])
def test_relative_days_in_typed_and_copied_offer(window, monkeypatch, pickup, delivery):
    from PySide6.QtTest import QTest
    window.populate(filled())
    for key, word in [('pu_day', pickup), ('del_day', delivery)]:
        entry = window.entries[key]
        entry.selectAll()
        QTest.keyClicks(entry, word)
    preview = window.offer.toPlainText()
    assert f'Ashville, OH- {pickup.title()}  @' in preview
    assert f'Charlotte, NC - {delivery.title()} @' in preview
    copied = []
    class Clipboard:
        def setText(self, text):
            copied.append(text)
    monkeypatch.setattr(QApplication, 'clipboard', lambda: Clipboard())
    window.review_and_copy()
    assert copied == [preview]


def test_same_load_rescan_preserves_manual_values(window):
    window.populate(filled())
    window.entries['rate'].setText('2400'); window.field_edited('rate')
    window.entries['commodity'].setText('Dry Goods'); window.field_edited('commodity')
    window.on_recognized('Dallas, TX\nHouston, TX\n$1000\nCommodity: Machinery','Test OCR',True)
    assert window.fields()['rate']=='2400'
    assert window.fields()['max_rate']=='1500'
    assert window.fields()['commodity']=='Dry Goods'


def test_total_miles_updates_preview_and_copy_after_edits(window,monkeypatch):
    window.populate(filled())
    window.entries['deadhead'].setText('67'); window.field_edited('deadhead')
    window.entries['miles'].setText('241'); window.field_edited('miles')
    assert 'Total Miles : 308\n' in window.offer.toPlainText()
    assert window.total_chip.text()=='308 mi  total'
    copied=[]
    class Clipboard:
        def setText(self,text): copied.append(text)
    monkeypatch.setattr(QApplication,'clipboard',lambda:Clipboard())
    window.review_and_copy()
    assert len(copied)==1 and 'Total Miles : 308\n' in copied[0]
    window.entries['rate'].clear(); window.field_edited('rate')
    assert window.total_chip.text()=='308 mi  total'
    window.entries['deadhead'].clear(); window.field_edited('deadhead')
    assert window.total_chip.text()=='— total'
    assert 'Total Miles : ___\n' in window.offer.toPlainText()


def test_new_load_from_crop_clears_commodity(window):
    image=QImage(150,80,QImage.Format.Format_RGB32); image.fill(QColor('white'))
    window.load_image(image)
    window.populate(filled())
    window.field_edited('commodity')
    window.view.selection=(10,10,100,50)
    window.scan_selection(preserve=False)
    assert window.fields()['commodity']==''
    assert 'commodity' not in window.manual_keys


def test_edits_during_initial_scan_not_overwritten(window):
    window.entries['max_rate'].setText('1600'); window.field_edited('max_rate')
    window.entries['rate'].setText('1450'); window.field_edited('rate')
    window.on_recognized('Ashville, OH\nCharlotte, NC\n$1400','Test OCR',False)
    assert window.fields()['max_rate']=='1600'
    assert window.fields()['rate']=='1450'


def test_screenshot_layout_reaches_offer_and_edited_copy(window, monkeypatch):
    raw = ('Trip\nDenver, CO (8)\nOmaha, NE\nRATE CALCULATOR\n'
           'Loaded miles\n510\nEquipment\nMARKET RATES\nSPOT RATE\n$1,800')
    layout = {
        'trip': ['Trip', 'Denver, CO (8)', '11/18/2026', 'ready now', 'Omaha, NE', '0700-1500'],
        'equipment': ['Equipment', 'Weight 16,000 lbs', 'Commodity Dry Goods'],
        'calculator': ['RATE CALCULATOR', 'Posted rate', '$1,500', 'Loaded miles', '510',
                       'Deadhead to pickup', '8'],
    }
    window.controller.completed.emit(raw, 'Test OCR', False, layout, None)
    assert window.ocr_text.toPlainText() == raw
    preview = window.offer.toPlainText()
    assert 'Wednesday, 11/18/2026  @Ready now' in preview
    assert 'Omaha, NE - ___ @7AM to 3PM' in preview
    assert 'Rate : $1500' in preview
    window.entries['del_day'].setText('11/19/2026')
    window.entries['max_rate'].setText('1600')
    monkeypatch.setattr(QMessageBox, 'exec', lambda _: pytest.fail('Complete offer opened a warning'))
    copied = []
    class Clipboard:
        def setText(self, text):
            copied.append(text)
    monkeypatch.setattr(QApplication, 'clipboard', lambda: Clipboard())
    window.review_and_copy()
    assert copied == [window.offer.toPlainText()]
    assert 'Thursday, 11/19/2026 @7AM to 3PM' in copied[0]


def test_invalid_currency_never_copied_or_crashes(window,monkeypatch):
    window.populate(filled())
    window.entries['max_rate'].setText('1e999'); window.field_edited('max_rate')
    called=[]
    monkeypatch.setattr(QApplication,'clipboard',lambda:called.append(True))
    window.review_and_copy()
    assert not called
    assert window.entries['max_rate'].property('state')=='invalid'


def test_save_draft_stays_in_isolated_data_folder(window,tmp_path,monkeypatch):
    window.populate(filled()); window.save_draft()
    saved=list((tmp_path/'drafts').glob('*.json'))
    assert len(saved)==1
    assert json.loads(saved[0].read_text())['fields']['rate']=='1400'
    window.entries['rate'].setText('1600'); window.save_draft()
    assert len(list((tmp_path/'drafts').glob('*.json')))==1
    assert json.loads(saved[0].read_text())['fields']['rate']=='1600'
    assert json.loads(saved[0].read_text())['fields']['commodity']=='General Freight'
    window.new_load()
    monkeypatch.setattr(QDialog,'exec',lambda _:QDialog.DialogCode.Accepted)
    window.open_drafts()
    assert window.fields()['commodity']=='General Freight'


def test_legacy_draft_has_blank_commodity_even_if_fak_was_enabled(window,tmp_path,monkeypatch):
    directory=tmp_path/'drafts'
    directory.mkdir()
    fields=filled()
    fields.pop('commodity')
    (directory/'legacy.json').write_text(json.dumps({'version':1,'fields':fields,'fak':True}))
    monkeypatch.setattr(QDialog,'exec',lambda _:QDialog.DialogCode.Accepted)
    window.open_drafts()
    assert window.fields()['commodity']==''
    assert 'Commodity: ___' in window.offer.toPlainText()
    assert 'FAK' not in window.offer.toPlainText()


def test_busy_disables_copy_then_restores(window):
    window.populate(filled()); window.set_busy(True)
    assert not window.copy_button.isEnabled()
    window.set_busy(False)
    assert window.copy_button.isEnabled()


def test_theme_and_settings_preserve_current_load_and_manual_edits(window):
    window.populate(filled())
    window.entries['rate'].setText('2400'); window.field_edited('rate')
    expected = window.fields()
    window.show_settings()
    window.set_theme(True)
    window.set_theme(False)
    window.show_review()
    assert window.fields() == expected
    assert 'rate' in window.manual_keys
    assert '$2400' in window.offer.toPlainText()


def test_text_settings_resize_everywhere_and_keep_bold_headings(window,app,tmp_path):
    window.populate(filled()); window.show(); app.processEvents()
    expected=window.fields()
    title_weight=window.route_title.font().weight()
    field_size=window.entries['commodity'].font().pixelSize()
    preview_size=window.offer.font().pixelSize()
    button_size=window.copy_button.font().pixelSize()
    window.show_settings()
    window.font_size.setValue(18)
    window.bold_regular.setChecked(True)
    app.processEvents()
    assert window.entries['commodity'].font().pixelSize()==field_size+4
    assert window.offer.font().pixelSize()==preview_size+4
    assert window.copy_button.font().pixelSize()==button_size+4
    assert window.entries['commodity'].font().weight()==600
    assert window.route_title.font().weight()==title_weight
    window.set_theme(True); window.set_theme(False); window.show_review()
    assert window.fields()==expected
    saved=json.loads((tmp_path/'preferences.json').read_text())
    assert saved['font_size']==18 and saved['bold_regular'] is True
    reopened=MainWindow(data_dir=tmp_path)
    try:
        assert reopened.font_size.value()==18 and reopened.bold_regular.isChecked()
        reopened.bold_regular.setChecked(False)
        assert reopened.entries['commodity'].font().weight()==400
        assert reopened.route_title.font().weight()==title_weight
    finally: reopened.close()


def test_largest_text_keeps_actions_within_compact_window(window,app):
    from PySide6.QtCore import QPoint,QRect
    window.resize(1100,740); window.show()
    window.font_size.setValue(20); window.bold_regular.setChecked(True)
    for _ in range(5): app.processEvents()
    for button in (window.save_button,window.copy_button):
        bounds=QRect(button.mapTo(window,QPoint(0,0)),button.size())
        assert window.rect().contains(bounds)
    window.show_settings(); app.processEvents()
    assert window.font_size.isVisible() and window.bold_regular.isVisible()
    assert window.workspace_scroll.horizontalScrollBar().maximum()==0
    editor=window.font_size.lineEdit()
    assert editor.width()>=editor.fontMetrics().horizontalAdvance(editor.text())
    assert editor.height()>=editor.fontMetrics().height()


def test_route_fields_remain_editable_and_drive_offer(window):
    window.populate(filled())
    for key, value in [('pu_location', 'Dallas, TX'), ('del_location', 'Houston, TX')]:
        assert not window.entries[key].isReadOnly()
        window.entries[key].setText(value)
        window.field_edited(key)
    assert 'Dallas, TX' in window.offer.toPlainText()
    assert 'Houston, TX' in window.offer.toPlainText()
    assert 'Ashville' not in window.offer.toPlainText()


@pytest.mark.parametrize('size', [(1440, 900), (1100, 740)])
def test_primary_actions_visible_without_scrolling(window, app, size):
    from PySide6.QtCore import QPoint, QRect
    window.populate(filled())
    window.resize(*size)
    window.show()
    for _ in range(5):
        app.processEvents()
    for button in (window.copy_button, window.save_button):
        assert button.isVisible()
        bounds = QRect(button.mapTo(window, QPoint(0, 0)), button.size())
        assert window.rect().contains(bounds), (size, button.text(), bounds)


def test_visible_commodity_input_updates_offer(window, app):
    from PySide6.QtTest import QTest
    window.populate(filled())
    window.resize(1440, 900)
    window.show()
    app.processEvents()
    entry=window.entries['commodity']
    assert entry.isVisible()
    entry.selectAll()
    QTest.keyClicks(entry,'FAK')
    assert '\nCommodity: FAK\n' in window.offer.toPlainText()
    assert 'commodity' in window.manual_keys


def test_missing_commodity_prompts_and_offers_quick_choices(window,app,monkeypatch):
    window.show()
    app.processEvents()
    window.on_recognized('Atlanta, GA\nColumbus, GA\n$1400','Test OCR',False)
    assert 'Commodity is empty' in window.review_label.text()

    # Choosing "Enter manually" focuses commodity without accessing the clipboard.
    monkeypatch.setattr(QApplication,'clipboard',lambda:pytest.fail('Clipboard was accessed'))
    def choose(button_label):
        def fake_exec(box):
            for btn in box.buttons():
                if btn.text()==button_label:
                    box._clicked=btn
                    return 0
            pytest.fail(f'Button {button_label!r} not found')
        monkeypatch.setattr(QMessageBox,'exec',fake_exec)
        monkeypatch.setattr(QMessageBox,'clickedButton',lambda box:getattr(box,'_clicked',None))

    choose('Enter manually')
    window.copy_button.click()
    assert window.entries['commodity'].hasFocus()
    assert 'Enter the commodity' in window.status_label.text()

    # Choosing "Freight of All Kinds" fills commodity and copies via incomplete-draft confirmation.
    copied=[]
    class Clipboard:
        def setText(self,text): copied.append(text)
    monkeypatch.setattr(QApplication,'clipboard',lambda:Clipboard())
    def choose_sequence(labels):
        seq=iter(labels)
        def fake_exec(box):
            wanted=next(seq)
            for btn in box.buttons():
                if btn.text()==wanted:
                    box._clicked=btn
                    return 0
            pytest.fail(f'Button {wanted!r} not found')
        monkeypatch.setattr(QMessageBox,'exec',fake_exec)
        monkeypatch.setattr(QMessageBox,'clickedButton',lambda box:getattr(box,'_clicked',None))

    choose_sequence(['Freight of All Kinds','Copy draft'])
    window.copy_button.click()
    assert window.fields()['commodity']=='Freight of All Kinds'
    assert copied and 'Commodity: Freight of All Kinds' in copied[0]

    # Choosing "Leave blank (___)" when other fields are filled copies ___ without a second confirmation.
    window.populate(dict(filled(),commodity=''))
    copied.clear()
    choose_sequence(['Leave blank (___)'])
    window.copy_button.click()
    assert copied and 'Commodity: ___' in copied[0]


def test_undo_replacement_restores_source_fields_edits_and_draft_identity(window, tmp_path):
    image=QImage(240,120,QImage.Format.Format_RGB32)
    image.fill(QColor('blue'))
    window.load_image(image,'first.png')
    window.populate(filled())
    window.entries['reference_id'].setText('R-001')
    window.field_edited('max_rate')
    window.ocr_text.setPlainText('First load')
    window.save_draft()
    original=window.fields()
    identity=window.draft_id
    window.view.restore_selection((10,15,60,55))
    window.load_image(image,'second.png')
    window.undo_button.click()
    assert window.fields()==original and window.draft_id==identity
    assert window.source_name=='first.png' and window.image==image
    assert window.view.selection==(10,15,60,55)
    assert window.ocr_text.toPlainText()=='First load' and 'max_rate' in window.manual_keys
    assert not window.undo_button.isEnabled()
    assert len(list((tmp_path/'drafts').glob('*.json')))==1


def test_reference_matches_legacy_draft_and_can_undo_open(window,tmp_path,monkeypatch):
    directory=tmp_path/'drafts'; directory.mkdir()
    legacy={'version':1,'id':'1'*32,'fields':filled(),
            'ocr_text':'Pickup: Atlanta, GA\nDelivery: Dallas, TX\nReference ID: AB-001'}
    (directory/'legacy.json').write_text(json.dumps(legacy),encoding='utf-8')
    window.on_recognized('Pickup: Miami, FL\nDelivery: Boston, MA\nReference ID: ab-001','Local OCR',False)
    assert window.fields()['reference_id'].lower()=='ab-001'
    assert not window.duplicate_button.isHidden()
    assert not window.saved_drafts('AB-01')
    assert len(window.saved_drafts('AB-001'))==1
    monkeypatch.setattr(QDialog,'exec',lambda _:QDialog.DialogCode.Accepted)
    window.duplicate_button.click()
    assert window.fields()['pu_location']=='Ashville, OH'
    window.undo_load()
    assert window.fields()['pu_location']=='Miami, FL' and window.draft_id is None
    assert not window.duplicate_button.isHidden()


def test_valid_mileage_with_units_shows_both_rates(window):
    window.populate(dict(filled(),deadhead='85 mi',miles='462 miles',rate='$1,200'))
    assert '$2.19/mi' in window.all_in_chip.text() and '$2.60/mi' in window.loaded_chip.text()
    assert window.deadhead_label.text()=='Deadhead 85 mi' and window.loaded_label.text()=='Loaded 462 mi'


def test_crop_source_uses_original_pixels_and_undo_restores_previous_evidence(window,monkeypatch):
    import source_evidence
    image=QImage(300,180,QImage.Format.Format_RGB32); image.fill(QColor('white'))
    window.load_image(image,'posting.png')
    original={'rate':[(50,70,100,90)]}
    window.evidence=original
    window.populate(filled())
    window.view.restore_selection((40,60,190,160))
    window.scan_selection(True)
    monkeypatch.setattr(source_evidence,'find_field_evidence',lambda *_:{'rate':[(5,10,35,20)]})
    window.on_recognized('Pickup: Austin, TX\nDelivery: Dallas, TX\nRate: $900','Test OCR',True,None,{'version':1})
    assert window.evidence['rate']==[(45,70,75,80)]
    window.reveal_source('rate')
    assert len(window.view.highlight_items)==1
    assert window.view.selection==(40,60,190,160)
    window.reveal_source('max_rate')
    assert not window.view.highlight_items
    window.undo_load()
    assert window.evidence==original and window.fields()['rate']=='1400'


def test_paste_in_settings_or_editable_field_keeps_load_but_preview_accepts_image(window,app,monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    window.populate(filled())
    window.show(); window.activateWindow(); app.processEvents()
    calls=[]
    monkeypatch.setattr(window,'paste_image',lambda:calls.append(True))
    def paste(widget):
        widget.setFocus(); app.processEvents()
        QTest.keyClick(widget,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier)
    window.show_settings(); paste(window.font_size)
    window.show_review(); paste(window.entries['commodity'])
    assert calls==[] and window.fields()['rate']=='1400'
    paste(window.offer)
    assert calls==[True]


def test_free_text_schedule_and_commodity_copy_verbatim(window,monkeypatch):
    window.populate(filled())
    edits={'pu_day':'ASAP','pu_time':'FCFS 8am CST','del_day':'Mon or Tue','del_time':'Drop & hook','commodity':"40' Steel / Mixed"}
    for key,val in edits.items():
        window.entries[key].setText(val); window.field_edited(key)
    copied=[]
    class Clipboard:
        def setText(self,text): copied.append(text)
    monkeypatch.setattr(QApplication,'clipboard',lambda:Clipboard())
    window.review_and_copy()
    assert len(copied)==1
    assert 'Ashville, OH- ASAP  @FCFS 8am CST' in copied[0]
    assert 'Charlotte, NC - Mon or Tue @Drop & hook' in copied[0]
    assert "Commodity: 40' Steel / Mixed" in copied[0]


def test_theme_and_glass_persist_immediately(window,tmp_path):
    window.set_theme(True)
    window.glass_toggle.setChecked(False)
    saved=json.loads((tmp_path/'preferences.json').read_text(encoding='utf-8'))
    assert saved['dark'] is True and saved['glass'] is False


def test_loaded_chip_and_mileage_bar_work_independently(window):
    window.populate(dict(filled(),rate='',max_rate='',deadhead='100',miles='400'))
    assert window.mileage_bar.value()==800
    window.entries['deadhead'].clear(); window.field_edited('deadhead')
    window.entries['rate'].setText('1200'); window.field_edited('rate')
    assert window.loaded_chip.text()=='$3.00/mi  loaded'


def test_max_rate_bumps_rpm_shortcut_and_nonblocking_sanity_warnings(window,monkeypatch):
    window.populate(dict(filled(),deadhead='80',miles='420',rate='1000',max_rate=''))
    window._bump_max_rate(100,0)
    assert window.fields()['max_rate']=='1100'
    window._bump_max_rate(100,0)
    assert window.fields()['max_rate']=='1200'
    window._bump_max_rate(200,0)
    assert window.fields()['max_rate']=='1400'
    window._bump_max_rate(-100,0)
    assert window.fields()['max_rate']=='1300'
    window._bump_max_rate(0,10)
    assert window.fields()['max_rate']=='1430'
    window._reset_max_rate_to_rate()
    assert window.fields()['max_rate']=='1000'

    # Works even when Rate is blank.
    window.entries['rate'].clear(); window.field_edited('rate')
    window.entries['max_rate'].setText('1500'); window.field_edited('max_rate')
    window._bump_max_rate(100,0)
    assert window.fields()['max_rate']=='1600'

    window.entries['rate'].setText('1000'); window.field_edited('rate')
    window.entries['max_rate'].setText('@2.50')
    copied=[]
    class Clipboard:
        def setText(self,text): copied.append(text)
    monkeypatch.setattr(QApplication,'clipboard',lambda:Clipboard())
    window.review_and_copy()
    assert window.fields()['max_rate']=='1250'
    assert 'Max $2.50/mi' in window.metrics_label.text()
    assert len(copied)==1

    window.entries['max_rate'].setText('900'); window.field_edited('max_rate')
    assert not window.sanity_label.isHidden()
    assert 'lower than Rate' in window.sanity_label.text()
    copied.clear()
    window.review_and_copy()
    assert len(copied)==1


def test_insights_strip_displays_alerts_and_copies_contacts(window,monkeypatch):
    window.on_recognized(
        "Trip\nAtlanta, GA\nDallas, TX\nRATE CALCULATOR\nLoaded miles\n800\nPosted rate\n$2,000\n"
        "Equipment\nFull\n53 ft\nVan\nContact: (404) 555-0134\n"
        "COMMENTS\nTeam required, Hazmat\nMARKET RATES",
        "Test OCR", False,
    )
    assert not window.insights_frame.isHidden()
    assert 'Van' in window.equip_chip.text()
    copied=[]
    class Clipboard:
        def setText(self,text): copied.append(text)
    monkeypatch.setattr(QApplication,'clipboard',lambda:Clipboard())
    window._copy_contact('(404) 555-0134')
    assert copied==['(404) 555-0134']


def test_paste_text_from_clipboard_extracts_load(window,monkeypatch):
    class Mime:
        def hasImage(self): return False
        def hasUrls(self): return False
        def hasText(self): return True
        def text(self): return "Pickup: Atlanta, GA\nDelivery: Dallas, TX\nWeight 40,000 lbs\nCommodity: Machinery\n$2,000"
    class Clipboard:
        def mimeData(self): return Mime()
    monkeypatch.setattr(QApplication,'clipboard',lambda:Clipboard())
    window.paste_image()
    assert window.fields()['pu_location']=='Atlanta, GA'
    assert window.fields()['commodity']=='Machinery'


def test_multi_step_undo_restores_multiple_loads(window):
    window.populate(dict(filled(),pu_location='Atlanta, GA'))
    window.new_load()
    window.populate(dict(filled(),pu_location='Dallas, TX'))
    window.new_load()
    assert len(window.load_history)==2
    window.undo_load()
    assert window.fields()['pu_location']=='Dallas, TX'
    assert window.undo_button.isEnabled()
    window.undo_load()
    assert window.fields()['pu_location']=='Atlanta, GA'
    assert not window.undo_button.isEnabled()


def test_drafts_dialog_filters_and_deletes_drafts(window,tmp_path,monkeypatch):
    from PySide6.QtWidgets import QLineEdit, QListWidget
    window.populate(dict(filled(),pu_location='Atlanta, GA',reference_id='REF-1'))
    window.save_draft()
    window.new_load()
    window.populate(dict(filled(),pu_location='Denver, CO',reference_id='REF-2'))
    window.save_draft()
    assert len(list((tmp_path/'drafts').glob('*.json')))==2

    def interact(dialog):
        search=dialog.findChild(QLineEdit)
        items=dialog.findChild(QListWidget)
        assert items.count()==2
        search.setText('Denver')
        assert items.count()==1
        monkeypatch.setattr(QMessageBox,'question',lambda *a,**kw:QMessageBox.StandardButton.Yes)
        for btn in dialog.findChildren(type(window.save_button)):
            if btn.text()=='Delete':
                btn.click()
                break
        assert items.count()==0
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog,'exec',interact)
    window.open_drafts()
    assert len(list((tmp_path/'drafts').glob('*.json')))==1


def test_clipboard_watch_only_scans_new_images_when_enabled(window,monkeypatch):
    img=QImage(80,60,QImage.Format.Format_RGB32); img.fill(QColor('white'))
    scanned=[]
    monkeypatch.setattr(window,'load_image',lambda im,name='':scanned.append(name))
    monkeypatch.setattr(window,'_clipboard_image',lambda:(img,True))
    window._on_clipboard_changed()
    assert scanned==[]

    window.set_clipboard_watch(True)
    # Turning auto-watch on seeds the current image so it does not re-scan immediately.
    window._on_clipboard_changed()
    assert scanned==[]

    img2=QImage(80,60,QImage.Format.Format_RGB32); img2.fill(QColor('black'))
    monkeypatch.setattr(window,'_clipboard_image',lambda:(img2,True))
    window._on_clipboard_changed()
    assert scanned==['Auto-captured screenshot']


def test_restore_last_unsaved_load_on_startup(window,tmp_path):
    window.populate(dict(filled(),pu_location='Savannah, GA',commodity='Paper Rolls'))
    window._save_session_state()
    assert (tmp_path/'session_state.json').exists()

    reopened=MainWindow(data_dir=tmp_path)
    try:
        assert reopened.fields()['pu_location']=='Savannah, GA'
        assert reopened.fields()['commodity']=='Paper Rolls'
        reopened.restore_toggle.setChecked(False)
        reopened._save_session_state()
    finally:
        reopened.close()

    reopened2=MainWindow(data_dir=tmp_path)
    try:
        assert reopened2.fields()['pu_location']==''
    finally:
        reopened2.close()


def test_about_page_shows_creator_and_version_and_preserves_load(window):
    from PySide6.QtWidgets import QLabel
    from main import APP_AUTHOR, APP_NAME, APP_VERSION

    window.populate(filled())
    window.entries['rate'].setText('2450'); window.field_edited('rate')
    expected=window.fields()

    window.about_nav.click()
    assert window.pages.currentIndex()==2
    assert window.about_nav.property('selected')=='true'

    about_widget=window.pages.widget(2)
    texts=' '.join(lbl.text() for lbl in about_widget.findChildren(QLabel))
    assert APP_NAME in texts
    assert APP_AUTHOR in texts
    assert 'Rahmat Rezaei' in texts
    assert APP_VERSION in texts

    window.set_theme(True)
    assert window.about_nav.property('selected')=='true'
    window.set_theme(False)
    assert window.about_nav.property('selected')=='true'

    window.show_review()
    assert window.fields()==expected
    assert 'rate' in window.manual_keys


def test_swap_locations_nbsp_paste_and_history_recording(window, monkeypatch):
    window.populate(filled())
    window.swap_button.click()
    assert window.fields()['pu_location'] == 'Charlotte, NC'
    assert window.fields()['del_location'] == 'Ashville, OH'

    # Web-copied NBSP in commodity normalizes cleanly instead of blocking copy.
    window.entries['commodity'].setText('General\u00a0Freight')
    window.field_edited('commodity')
    assert window.fields()['commodity'] == 'General Freight'

    copied = []
    class Clipboard:
        def setText(self, text): copied.append(text)
    monkeypatch.setattr(QApplication, 'clipboard', lambda: Clipboard())
    window.review_and_copy()
    assert len(copied) == 1
    assert window.copy_button.text() == 'Copied ✓'
    entries = window.history_store.list_entries()
    assert len(entries) == 1
    assert entries[0]['fields']['pu_location'] == 'Charlotte, NC'

    # Optional Reference ID line toggles cleanly.
    window.entries['reference_id'].setText('REF-42'); window.field_edited('reference_id')
    window.include_ref_toggle.setChecked(True)
    assert window.offer.toPlainText().endswith('\nReference ID: REF-42')
    window.include_ref_toggle.setChecked(False)
    assert 'REF-42' not in window.offer.toPlainText()


def test_drafts_empty_search_message_and_security_image_guards(window, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QLabel, QLineEdit, QListWidget

    window.populate(dict(filled(), pu_location='Atlanta, GA'))
    window.save_draft()

    def check_empty_search(dialog):
        search = dialog.findChild(QLineEdit)
        items = dialog.findChild(QListWidget)
        search.setText('NoSuchCity')
        assert items.count() == 0
        labels = [lbl.text() for lbl in dialog.findChildren(QLabel) if not lbl.isHidden()]
        assert any('No drafts match' in t for t in labels)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, 'exec', check_empty_search)
    window.open_drafts()

    # UNC paths and oversized images are rejected safely.
    window.open_image(r'\\evil-server\share\load.png')
    assert 'blocked' in window.status_label.text().lower()

    # Mid-drag image replacement never crashes ScreenshotView.
    img = QImage(200, 120, QImage.Format.Format_RGB32)
    img.fill(QColor('white'))
    window.view.set_image(img)
    window.view.anchor = window.view.mapToScene(QPoint(20, 20))
    window.view.set_image(None)
    move_evt = QMouseEvent(QEvent.Type.MouseMove, QPoint(40, 40), QPoint(40, 40), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    rel_evt = QMouseEvent(QEvent.Type.MouseButtonRelease, QPoint(40, 40), QPoint(40, 40), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    window.view.mouseMoveEvent(move_evt)
    window.view.mouseReleaseEvent(rel_evt)


def test_pin_on_top_and_custom_quick_commodities_persist(window, tmp_path):
    from PySide6.QtCore import Qt
    window.pin_button.click()
    assert window.pin_button.isChecked()
    assert bool(window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)

    window.quick_commodities_edit.setText('Steel, Lumber, Produce')
    window._quick_commodities_changed()
    assert [b.text() for b in window.commodity_chip_buttons] == ['Steel', 'Lumber', 'Produce']

    reopened = MainWindow(data_dir=tmp_path)
    try:
        assert reopened.pin_button.isChecked()
        assert [b.text() for b in reopened.commodity_chip_buttons] == ['Steel', 'Lumber', 'Produce']
    finally:
        reopened.close()


def test_undo_text_paste_restores_previous_source(window, monkeypatch):
    window.populate(filled())
    window.ocr_text.setPlainText('Original source')
    class Mime:
        def hasImage(self): return False
        def hasUrls(self): return False
        def hasText(self): return True
        def text(self): return 'Pickup: Atlanta, GA\nDelivery: Dallas, TX'
        def mimeData(self): return self
    monkeypatch.setattr(QApplication, 'clipboard', lambda: Mime())
    window.paste_image()
    assert window.fields()['pu_location'] == 'Atlanta, GA'
    window.undo_load()
    assert window.ocr_text.toPlainText() == 'Original source'
    assert window.fields()['pu_location'] == 'Ashville, OH'


def test_clear_session_survives_autosave_and_close(window, tmp_path, monkeypatch):
    window.populate(filled())
    window._save_session_state()
    window.history_store.record(window.fields(), 'Previous offer')
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    window._clear_local_session_and_history()
    window.refresh_offer()
    window._save_session_state()
    window.close()
    assert not (tmp_path / 'session_state.json').exists()
    assert not window.history_store.path.exists()
    assert window.fields()['commodity'] == 'General Freight'


def test_autosave_resumes_after_edits(window, tmp_path, monkeypatch):
    window.populate(filled())
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    window._clear_local_session_and_history()
    window.entries['commodity'].setText('Dry goods')
    window._save_session_state()
    assert json.loads((tmp_path / 'session_state.json').read_text('utf-8'))['fields']['commodity'] == 'Dry goods'


def test_expired_snip_ignores_next_clipboard_change(window, monkeypatch):
    window._pending_snip = True
    window._cancel_pending_snip()
    monkeypatch.setattr(window, '_clipboard_image', lambda: pytest.fail('unexpected clipboard read'))
    window._on_clipboard_changed()


def test_large_text_does_not_replace_load(window):
    window.populate(filled())
    window._extract_new_text('x' * 100001)
    assert window.fields()['pu_location'] == 'Ashville, OH'


def test_undo_budget_counts_shared_screenshot_once(window, monkeypatch):
    monkeypatch.setattr('main.UNDO_IMAGE_BUDGET', 500)
    window.image = QImage(10, 10, QImage.Format.Format_RGB32)
    window.last_scan_image = window.image
    window.remember_load()
    window.remember_load()
    assert len(window.load_history) == 2
    window.image = window.last_scan_image = window.image.copy()
    window.remember_load()
    assert len(window.load_history) == 1
