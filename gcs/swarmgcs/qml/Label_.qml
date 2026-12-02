import QtQuick
import "."
// Text that can be selected with the mouse and copied (Ctrl+C). Text too long for its width ends in
// "…"; copying up to there gives the whole text. A click that selects nothing goes to whatever the
// label stands on: the nearest parent with a labelClicked() function (cards, the top bar).
Item {
    id: l
    property string text
    property color color: T.text
    property alias font: ed.font
    property int elide: Text.ElideRight
    property int wrapMode: Text.NoWrap
    property int horizontalAlignment: Text.AlignLeft
    property int verticalAlignment: Text.AlignVCenter
    readonly property bool cut: elide !== Text.ElideNone && wrapMode === Text.NoWrap && width > 0 && width + 1 < tm.advanceWidth
    implicitWidth: wrapMode === Text.NoWrap ? Math.ceil(tm.advanceWidth) + 1 : ed.implicitWidth
    implicitHeight: ed.contentHeight
    TextMetrics { id: tm; font: ed.font; text: l.text }
    TextMetrics { id: short_; font: ed.font; text: l.cut ? l.text : ""; elide: Text.ElideRight; elideWidth: l.cut ? l.width : 0 }
    TextEdit { id: ed; anchors.fill: parent; readOnly: true; selectByMouse: true; textFormat: TextEdit.PlainText
        text: l.cut ? short_.elidedText : l.text; color: l.color; font.pixelSize: T.body; font.features: { "tnum": 1 }
        selectionColor: T.primary; selectedTextColor: "#101010"
        wrapMode: l.wrapMode === Text.NoWrap ? TextEdit.NoWrap : l.wrapMode === Text.WrapAnywhere ? TextEdit.WrapAnywhere : TextEdit.Wrap
        horizontalAlignment: l.horizontalAlignment; verticalAlignment: l.verticalAlignment
        Keys.onPressed: e => { if (e.matches(StandardKey.Copy) && selectedText !== "") {
            gcs.copy(l.cut && selectionEnd === length ? l.text.substring(selectionStart) : selectedText); e.accepted = true } }
        // here and not on the label: only a handler of the text itself still hears a press the text takes
        TapHandler { onTapped: { if (ed.selectedText !== "") return
            for (let i = l.parent; i; i = i.parent) if (i.labelClicked) { i.labelClicked(); return } } } }
}
