import QtQuick
import QtQuick.Controls.Basic
import "."
Item {
    id: i
    property string icon
    property string title
    property string text
    property string state_
    property var rows: []
    property string action: ""
    property string tip                 // one line of help, while the mouse rests on it
    signal act
    // a choice of one in the popup: [{ value, text, note, off }], its headline, and the value that counts now
    property var choices: []
    property string ask: ""
    property string chosen: ""
    signal chose(string value)
    // more dropdowns under that one, each a short list: [{ key, ask, chosen, choices: [{value, text}] }].
    // They answer through picked(), so one popup can hold several questions.
    property var picks: []
    signal picked(string key, string value)
    readonly property bool over: gcs.qgc.window !== null      // QGroundControl's window would cover it
    width: r.implicitWidth + 18; height: parent ? parent.height : 44
    function labelClicked() { pop.visible ? pop.close() : pop.open() }
    HoverHandler { id: hov }
    ToolTip.text: i.tip; ToolTip.visible: i.tip !== "" && hov.hovered && !pop.visible; ToolTip.delay: T.tipWait
    Rectangle { anchors { fill: parent; topMargin: 5; bottomMargin: 5 } radius: 3; color: hov.hovered || pop.visible ? "#22ffffff" : "transparent" }
    MouseArea { anchors.fill: parent; onClicked: i.labelClicked() }
    Row { id: r; anchors.centerIn: parent; spacing: 8
        Icon { name: i.icon; color: T.state(i.state_); anchors.verticalCenter: parent.verticalCenter }
        Label_ { text: i.text; visible: i.text !== ""; width: Math.min(implicitWidth, 150); anchors.verticalCenter: parent.verticalCenter }
        Text { visible: i.choices.length > 0; text: "▾"; color: T.text; font.pixelSize: T.body; anchors.verticalCenter: parent.verticalCenter } }
    Popup { id: pop; popupType: i.over ? Popup.Window : Popup.Item; y: i.height; x: Math.min(0, i.width - width); width: 340; padding: 14; closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent; enter: null; exit: null
        background: Rectangle { color: T.panel; border.color: T.lineHi; radius: 4 }
        contentItem: Column { spacing: 8
            Label_ { text: i.title; font.pixelSize: T.head; font.weight: Font.DemiBold }
            Rectangle { width: parent.width; height: 1; color: T.line }
            Repeater { model: i.rows
                Item { required property var modelData; width: 312; height: Math.max(18, val.implicitHeight)
                    Label_ { text: modelData[0]; color: T.dim; height: 18 }
                    Label_ { id: val; anchors.right: parent.right; width: 200; horizontalAlignment: Text.AlignRight; wrapMode: Text.Wrap; text: modelData[1] || "--" } } }
            Rectangle { visible: i.choices.length > 0; width: parent.width; height: 1; color: T.line }
            Label_ { visible: i.choices.length > 0; text: i.ask; font.weight: Font.DemiBold }
            Column { visible: i.choices.length > 0; width: parent.width; spacing: 2
                Repeater { model: i.choices
                    Rectangle { id: o; required property var modelData; readonly property bool on: modelData.value === i.chosen
                        function labelClicked() { pop.close(); if (!on) i.chose(modelData.value) }
                        width: parent.width; height: 40; radius: 3; color: oh.hovered ? T.buttonHi : on ? T.button : T.field
                        HoverHandler { id: oh }
                        MouseArea { anchors.fill: parent; onClicked: o.labelClicked() }
                        Label_ { x: 10; y: 4; height: 17; width: o.width - 20; text: o.modelData.text; color: o.modelData.off ? T.dim : T.text }
                        Label_ { x: 10; y: 21; height: 15; width: o.width - 20; text: o.modelData.note; color: o.on ? T.text : T.dim; font.pixelSize: T.small } } } }
            Btn { visible: i.action !== ""; text: i.action; width: parent.width; onClicked: i.act() }
            Repeater { model: i.picks
                Column { required property var modelData; width: 312; spacing: 4
                    readonly property int at: Math.max(0, modelData.choices.findIndex(c => c.value === modelData.chosen))
                    Rectangle { width: parent.width; height: 1; color: T.line }
                    Label_ { text: modelData.ask; font.weight: Font.DemiBold }
                    Combo { width: parent.width; implicitWidth: parent.width; tip: modelData.tip || ""
                        model: modelData.choices; currentIndex: parent.at
                        onActivated: { i.picked(modelData.key, currentValue); currentIndex = Qt.binding(() => parent.at) } } } } } }
}
