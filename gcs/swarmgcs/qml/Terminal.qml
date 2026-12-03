import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import Castor 1.0
import "."
// SSH terminals to the Pis (term.py): one at a time with tabs, or all of them side by side.
Item {
    id: p
    property int current: 0
    property bool tiles: false
    readonly property var all: gcs.terms.list
    readonly property int n: all.length
    onNChanged: current = Math.max(0, Math.min(current, n - 1))
    function show(i) { p.current = i; Qt.callLater(focusTerm) }
    function focusTerm() { const t = views.itemAt(p.current); if (t && p.visible) t.view.forceActiveFocus() }
    onVisibleChanged: if (visible) Qt.callLater(focusTerm)
    // number of a terminal among those of the same Pi, 0 if it is the only one
    function nth(i) { const s = p.all[i]; const same = p.all.filter(x => x.name === s.name); return same.length > 1 ? p.all.slice(0, i + 1).filter(x => x.name === s.name).length : 0 }
    ColumnLayout { anchors { fill: parent; margins: 8 } spacing: 8
        RowLayout { Layout.fillWidth: true; Layout.maximumHeight: T.control; spacing: 6
            Repeater { model: p.n
                Rectangle { id: tab; required property int index; readonly property var s: p.all[index] || null; readonly property bool on: !p.tiles && p.current === index
                    function labelClicked() { p.show(tab.index) }
                    implicitWidth: tt.implicitWidth + 46; implicitHeight: T.control; radius: 3; color: on ? T.button : th.hovered ? T.panelHead : T.panel; border.color: T.line
                    HoverHandler { id: th }
                    Rectangle { width: parent.width; height: 3; radius: 2; color: tab.s ? tab.s.color : T.faint }
                    MouseArea { anchors.fill: parent; acceptedButtons: Qt.LeftButton; onClicked: tab.labelClicked() }
                    Label_ { id: tt; x: 10; height: parent.height; text: tab.s ? tab.s.title + (p.nth(tab.index) ? "  " + p.nth(tab.index) : "") : ""; color: tab.s && !tab.s.running ? T.dim : T.text }
                    // closing ends what runs in it, so it asks once more while the connection lives
                    Text { id: tx; property bool sure: false; anchors { right: parent.right; rightMargin: 9 } height: parent.height; verticalAlignment: Text.AlignVCenter
                        text: sure ? "?" : "\u00d7"; color: sure ? T.state("warn") : tc.containsMouse ? T.text : T.dim; font.pixelSize: T.body; font.weight: Font.DemiBold
                        Timer { id: calm; interval: 3000; onTriggered: tx.sure = false }
                        MouseArea { id: tc; anchors { fill: parent; margins: -7 } hoverEnabled: true
                            ToolTip.visible: containsMouse; ToolTip.delay: 500; ToolTip.text: tx.sure ? "Click again: what runs in it ends" : "Close this terminal"
                            onClicked: { if (tx.sure || !tab.s.running) gcs.terms.close(tab.index); else { tx.sure = true; calm.restart() } } } } } }
            Btn { id: add; visible: p.n > 0; text: "New  ▾"; onClicked: menu.visible ? menu.close() : menu.open()
                Popup { id: menu; y: add.height + 4; width: 240; padding: 6; enter: null; exit: null; closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                    background: Rectangle { color: T.panel; border.color: T.lineHi; radius: 4 }
                    contentItem: Column { spacing: 2
                        Repeater { model: gcs.fleet.length
                            Rectangle { id: mi; required property int index; readonly property var h: gcs.fleet[index] || ({}); width: 228; height: 28; radius: 3; color: mh.hovered ? T.buttonHi : T.field
                                function labelClicked() { menu.close(); gcs.termOpen(mi.h.name) }
                                HoverHandler { id: mh }
                                MouseArea { anchors.fill: parent; onClicked: mi.labelClicked() }
                                Label_ { x: 10; height: 28; text: mi.h.title || "" }
                                Label_ { anchors { right: parent.right; rightMargin: 10 } height: 28; text: mi.h.status || ""; color: T.state(mi.h.state); font.pixelSize: T.small } } } } } }
            Item { Layout.fillWidth: true }
            Row { visible: p.n > 1; spacing: 2; Layout.preferredHeight: T.control
                Chip { y: 2; text: "One"; on: !p.tiles; onClicked: { p.tiles = false; Qt.callLater(p.focusTerm) } }
                Chip { y: 2; text: "Side by side"; on: p.tiles; onClicked: { p.tiles = true; Qt.callLater(p.focusTerm) } } }
            Btn { visible: p.n > 0; text: "A−"; onClicked: gcs.terms.zoom(-1); ToolTip.visible: hovered; ToolTip.delay: 600; ToolTip.text: "Smaller text (Ctrl+−)" }
            Btn { visible: p.n > 0; text: "A+"; onClicked: gcs.terms.zoom(1); ToolTip.visible: hovered; ToolTip.delay: 600; ToolTip.text: "Larger text (Ctrl++)" }
            Btn { visible: p.n > 0; text: "Copy"; onClicked: { const t = views.itemAt(p.current); t.view.copy(); t.view.forceActiveFocus() }
                ToolTip.visible: hovered; ToolTip.delay: 600; ToolTip.text: "The marked text (Ctrl+Shift+C)" }
            Btn { visible: p.n > 0; text: "Paste"; onClicked: { const t = views.itemAt(p.current); t.view.paste(); t.view.forceActiveFocus() }
                ToolTip.visible: hovered; ToolTip.delay: 600; ToolTip.text: "Ctrl+Shift+V" } }
        GridLayout { Layout.fillWidth: true; Layout.fillHeight: true; visible: p.n > 0; columns: p.tiles ? Math.ceil(Math.sqrt(p.n)) : 1; rowSpacing: 8; columnSpacing: 8; uniformCellWidths: true; uniformCellHeights: true
            Repeater { id: views; model: p.n
                Rectangle { id: box; required property int index; readonly property var s: p.all[index] || null; property alias view: tv
                    visible: p.tiles || p.current === index; Layout.fillWidth: true; Layout.fillHeight: true; color: T.toolbar; radius: 3
                    border.color: tv.activeFocus ? T.primary : T.line
                    Rectangle { id: hd; visible: p.tiles; x: 1; y: 1; width: parent.width - 2; height: visible ? 22 : 0; color: T.panelHead
                        Rectangle { width: 4; height: parent.height; color: box.s ? box.s.color : T.faint }
                        Label_ { x: 12; height: parent.height; text: box.s ? box.s.title + (p.nth(box.index) ? "  " + p.nth(box.index) : "") : ""; font.pixelSize: T.small } }
                    TerminalView { id: tv; anchors { fill: parent; margins: 1; topMargin: hd.height + 1; rightMargin: 11 } session: box.s; fontSize: gcs.terms.size; focus: true
                        onZoom: d => gcs.terms.zoom(d); onActiveFocusChanged: if (activeFocus) p.current = box.index
                        Image { source: tv.picture; width: tv.area.width; height: tv.area.height; cache: false; smooth: false } }
                    // where the text shown stands in all of it; drag or wheel
                    Rectangle { id: track; visible: tv.lines > 0; anchors { right: parent.right; top: tv.top; bottom: tv.bottom; margins: 1 } width: 9; color: T.window
                        readonly property real page: Math.max(24, height * height / (height + tv.lines * 16))
                        Rectangle { width: 7; x: 1; radius: 3; height: track.page; color: ta.containsMouse || ta.pressed ? T.buttonHi : T.field
                            y: (track.height - height) * (1 - tv.above / Math.max(1, tv.lines)) }
                        MouseArea { id: ta; anchors.fill: parent; hoverEnabled: true
                            function to(y) { tv.scroll(Math.round((1 - Math.max(0, Math.min(1, (y - track.page / 2) / (track.height - track.page)))) * tv.lines) - tv.above) }
                            onPressed: m => to(m.y); onPositionChanged: m => { if (pressed) to(m.y) } } } } } }
        // nothing open yet
        Item { Layout.fillWidth: true; Layout.fillHeight: true; visible: p.n === 0
            Column { anchors.centerIn: parent; spacing: 8; width: 340
                Label_ { text: "Open a terminal on"; font.pixelSize: T.head; font.weight: Font.DemiBold }
                Repeater { model: gcs.fleet.length
                    Rectangle { id: oi; required property int index; readonly property var h: gcs.fleet[index] || ({}); width: 340; height: 40; radius: 4; color: oh.hovered ? T.panelHead : T.panel; border.color: oh.hovered ? T.lineHi : T.line
                        function labelClicked() { gcs.termOpen(oi.h.name) }
                        HoverHandler { id: oh }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: oi.labelClicked() }
                        Rectangle { width: 4; height: parent.height; radius: 2; color: oi.h.color || T.faint }
                        Label_ { x: 16; height: 40; text: oi.h.title || ""; font.weight: Font.DemiBold }
                        Label_ { anchors { right: parent.right; rightMargin: 14 } height: 40; text: oi.h.status || ""; color: T.state(oi.h.state); font.pixelSize: T.small } } }
                Label_ { width: parent.width; wrapMode: Text.WordWrap; color: T.faint; font.pixelSize: T.small
                    text: "SSH with this laptop's key. Closing a terminal ends what runs in it; deploys and logs have their own connection." } } } }
}
