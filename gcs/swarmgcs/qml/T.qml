pragma Singleton
import QtQuick
QtObject {
    readonly property color window: "#222222"
    readonly property color toolbar: "#181818"
    readonly property color panel: "#2a2a2a"
    readonly property color panelHead: "#303030"
    readonly property color field: "#383838"
    readonly property color line: "#3f3f3f"
    readonly property color lineHi: "#6a6a6a"
    readonly property color text: "#f2f2f2"
    readonly property color dim: "#a2a2a2"
    readonly property color faint: "#666666"
    readonly property color button: "#626270"
    readonly property color buttonHi: "#75758a"
    readonly property color primary: "#8cb3be"
    function state(s) { return s === "good" ? "#3fc46b" : s === "warn" ? "#e39a1c" : s === "bad" ? "#f0524f" : s === "off" ? faint : text }
    function bar(s) { return s === "good" ? "#1e6b3a" : s === "warn" ? "#8a5a05" : s === "bad" ? "#9c2320" : "#3a3a3a" }
}
