import QtQuick
import QtQuick.Controls.Basic
import "."
// One line of help for whatever it is put in: Tip { text: "..." } inside any Item, Rectangle or
// Label_ (the buttons, chips, links, fields and switches have a tip property of their own). It
// covers the item it is in but takes no clicks, so the item works as before. Not straight into a
// Row, a Column or a Layout: those would give it a place of its own.
Item {
    id: t
    property string text
    anchors.fill: parent
    HoverHandler { id: h }
    ToolTip.text: t.text
    ToolTip.visible: t.text !== "" && h.hovered
    ToolTip.delay: T.tipWait
}
