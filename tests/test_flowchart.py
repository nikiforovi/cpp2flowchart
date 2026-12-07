"""Flowchart graph, layout and SVG rendering tests."""

import xml.etree.ElementTree as ET

from flowchart.convert import convert, convert_to_svg
from flowchart.graph import build_graphs
from flowchart.parser import parse_cpp


def graph_of(src):
    return build_graphs(parse_cpp(src))[0]


def node_texts(g):
    return [n.text for n in g.nodes]


class TestGraph:
    def test_straight_line(self):
        g = graph_of("void f() { a = 1; b = 2; }")
        # start -> a -> b -> end
        chain = [e for e in g.edges if e.down]
        assert len(chain) == 3

    def test_if_branches(self):
        g = graph_of("void f() { if (c) a(); else b(); }")
        dec = [n for n in g.nodes if n.kind == "decision"]
        assert len(dec) == 1
        out_edges = [e for e in g.edges if e.src == dec[0].id]
        labels = {e.label for e in out_edges}
        assert labels == {"да", "нет"}
        # else branch sits one column to the right
        io_nodes = [n for n in g.nodes if n.kind == "process"]
        cols = {n.text: n.col for n in io_nodes}
        assert cols["a()"] == 0
        assert cols["b()"] == 1

    def test_while_loop_back(self):
        g = graph_of("void f() { while (c) a(); }")
        dec = next(n for n in g.nodes if n.kind == "decision")
        # body flows down from the condition; the back edge joins the
        # entry line above the condition (GOST: not into the diamond)
        down = [e for e in g.edges if e.src == dec.id and e.src_port == "b"]
        back = [
            e for e in g.edges
            if e.dst == dec.id and e.dst_port == "t" and not e.down
        ]
        assert len(down) == 1 and len(back) == 1

    def test_break_exits_loop(self):
        g = graph_of("void f() { while (c) { if (d) break; a(); } b(); }")
        # GOST has no break block: the "да" line of the condition that
        # guards the break runs straight to the statement after the loop
        assert "break" not in node_texts(g)
        brk = next(n for n in g.nodes if n.text == "d")
        jumps = [e for e in g.edges if e.src == brk.id and e.jump]
        assert len(jumps) == 1 and jumps[0].label == "да"
        dst = next(n for n in g.nodes if n.id == jumps[0].dst)
        assert dst.text == "b()"

    def test_continue_returns_to_condition(self):
        g = graph_of("void f() { while (c) { if (d) continue; a(); } }")
        assert "continue" not in node_texts(g)
        cont = next(n for n in g.nodes if n.text == "d")
        dec = next(n for n in g.nodes if n.kind == "decision" and n.text == "c")
        # continue may first join a shared junction with the other
        # loop-back tail (so the two don't draw overlapping back edges),
        # but it must still reach the condition eventually
        seen = {cont.id}
        frontier = {cont.id}
        while frontier:
            frontier = {e.dst for e in g.edges if e.src in frontier} - seen
            seen |= frontier
        assert dec.id in seen

    def test_switch_columns(self):
        src = """
        void f(int x) {
            switch (x) {
                case 1: a(); break;
                case 2: b(); break;
            }
        }
        """
        g = graph_of(src)
        by_text = {n.text: n.col for n in g.nodes}
        # symmetric fan of the two visible cases + rightmost bypass:
        # offsets [-1, 0, +1] around the decision diamond
        sw = next(n for n in g.nodes if n.kind == "decision")
        assert by_text["a()"] == sw.col - 1
        assert by_text["b()"] == sw.col
        assert by_text["a()"] + by_text["b()"] == 2 * sw.col - 1

    def test_return_goes_to_return_terminator(self):
        g = graph_of("void f() { g(); return 1; }")
        ret = next(n for n in g.nodes if n.text.startswith("return"))
        edges = [e for e in g.edges if e.src == ret.id]
        assert len(edges) == 1
        assert edges[0].dst == g.ret

    def test_main_hides_return(self):
        g = graph_of("int main() { a = 1; return 0; }")
        texts = node_texts(g)
        assert not any(t.startswith("return") for t in texts)
        assert "Начало" in texts and "Конец" in texts
        # unused "Возврат" terminator is hidden
        ret_node = next(n for n in g.nodes if n.id == g.ret)
        assert ret_node.kind == "skip"

    def test_subroutine_params_in_start_terminator(self):
        g = graph_of("int add(int a, int b) { return a + b; }")
        start = next(n for n in g.nodes if n.id == g.start)
        assert start.text == "add(a, b)"
        assert start.col == 0
        assert not any(n.kind == "io" for n in g.nodes)

    def test_user_call_is_predefined_process(self):
        src = "void helper() {} void f() { helper(); }"
        prog = parse_cpp(src)
        from flowchart.graph import build_graphs
        gs = build_graphs(prog)
        f = next(g for g in gs if g.name == "f")
        call = next(n for n in f.nodes if n.text.startswith("helper"))
        assert call.kind == "predef"

    def test_main_sorts_first(self):
        src = "void helper() {} int main() { return 0; }"
        from flowchart.graph import build_graphs
        gs = build_graphs(parse_cpp(src))
        assert [g.name for g in gs] == ["main", "helper"]


class TestStructMethods:
    SRC = """
    struct Stack {
        int top;
        void push(int v) { top = v; }
        int pop() { return top; }
    };
    int main() {
        Stack s;
        s.push(1);
        int x = s.pop();
        return 0;
    }
    """

    def test_method_charts_are_built(self):
        gs = build_graphs(parse_cpp(self.SRC))
        assert [g.name for g in gs] == ["main", "Stack::push", "Stack::pop"]
        start = next(n for n in gs[1].nodes if n.id == gs[1].start)
        # the terminator carries the struct name, like a subroutine name
        assert start.text == "Stack::push(v)"

    def test_calls_are_predefined_processes(self):
        g = next(g for g in build_graphs(parse_cpp(self.SRC))
                 if g.name == "main")
        call = next(n for n in g.nodes if n.text == "s.push(1)")
        assert call.kind == "predef"
        decl = next(n for n in g.nodes if n.text == "x = s.pop()")
        assert decl.kind == "predef"

    def test_receiver_is_not_dropped(self):
        g = next(g for g in build_graphs(parse_cpp(self.SRC))
                 if g.name == "main")
        texts = node_texts(g)
        assert "s.push(1)" in texts
        assert "push(1)" not in texts


def _overlaps(g):
    bad = []
    ns = g.nodes
    for i in range(len(ns)):
        for j in range(i + 1, len(ns)):
            a, b = ns[i], ns[j]
            if (a.x < b.x + b.w and b.x < a.x + a.w
                    and a.y < b.y + b.h and b.y < a.y + a.h):
                bad.append((a, b))
    return bad


DEMO = """
#include <iostream>
using namespace std;
int main() {
    int n, sum = 0;
    cin >> n;
    for (int i = 1; i <= n; i++) sum += i;
    if (sum > 100) cout << "big" << endl;
    else cout << "small" << endl;
    int k = 0;
    do { k++; } while (k < 3);
    while (k > 0) { k--; if (k == 2) continue; if (k == 1) break; }
    switch (k) {
        case 0: cout << "zero"; break;
        case 1: cout << "one"; break;
        default: cout << "other";
    }
    return 0;
}
"""


class TestTerminators:
    def test_subroutine_has_single_return_terminator(self):
        g = graph_of("int f(int x) { if (x > 0) return 1; return 0; }")
        visible = [n.text for n in g.nodes if n.kind != "skip"]
        # GOST: a subroutine returns to its caller - no "Конец" block
        assert visible.count("Возврат") == 1
        assert "Конец" not in visible
        ret = next(n for n in g.nodes if n.text == "Возврат")
        # exactly one line enters the terminator (all exits merge first)
        assert len([e for e in g.edges if e.dst == ret.id]) == 1
        returns = [n for n in g.nodes if n.text.startswith("return")]
        assert len(returns) == 2
        for n in returns:
            seen, frontier = {n.id}, {n.id}
            while frontier:
                frontier = {e.dst for e in g.edges if e.src in frontier} - seen
                seen |= frontier
            assert ret.id in seen

    def test_branch_join_into_terminator_has_arrow(self):
        from flowchart.layout import edge_arrow
        src = ("struct S { int m(int x) { if (x) { a(); return 1; } "
               "else { b(); return 2; } } };")
        g = convert(src)[0]
        ret = next(n for n in g.nodes if n.lines == ["Возврат"])
        junction = next(n for n in g.nodes if n.kind == "merge")
        joins = [e for e in g.edges if e.dst == junction.id]
        # the side branch joins the main line: GOST arrow at the junction
        assert joins and any(edge_arrow(e.points, e.arrow) for e in joins)
        # and a single line runs from the junction into the terminator
        assert len([e for e in g.edges if e.dst == ret.id]) == 1

    def test_fall_through_ends_at_return(self):
        g = graph_of("void helper() { a(); }")
        ret = next(n for n in g.nodes if n.text == "Возврат")
        a = next(n for n in g.nodes if n.text == "a()")
        assert ret.kind == "terminal"
        assert any(e.src == a.id and e.dst == ret.id for e in g.edges)
        assert "Конец" not in [n.text for n in g.nodes if n.kind != "skip"]

    def test_main_keeps_single_end(self):
        g = graph_of("int main() { if (c) return a; return b; }")
        visible = [n.text for n in g.nodes if n.kind != "skip"]
        assert visible.count("Конец") == 1
        assert "Возврат" not in visible


class TestLayout:
    def test_no_node_overlaps_demo(self):
        g = convert(DEMO)[0]
        assert not _overlaps(g), [
            (a.id, a.lines, b.id, b.lines) for a, b in _overlaps(g)
        ]

    def test_end_is_lowest(self):
        g = convert(DEMO)[0]
        end = next(n for n in g.nodes if n.id == g.end)
        bottom = max(
            n.y + n.h for n in g.nodes if n.id not in (g.start, g.end)
        )
        assert end.y >= bottom

    def test_no_jump_blocks_anywhere(self):
        # GOST 19.701-90 knows no break/continue block
        for g in convert(DEMO):
            assert not any(n.kind == "connector" for n in g.nodes)
            assert not any(set(n.lines) & {"break", "continue"}
                           for n in g.nodes)

    def test_edges_have_points(self):
        for g in convert(DEMO):
            for e in g.edges:
                assert len(e.points) >= 2


class TestSvg:
    def test_valid_xml(self):
        root = ET.fromstring(convert_to_svg(DEMO))
        assert root.tag.endswith("svg")

    def test_contains_nodes_and_arrows(self):
        svg = convert_to_svg(DEMO)
        assert "Ввод: n" in svg
        assert "arrow" in svg
        assert "<polygon" in svg  # decisions / io present

    def test_branch_labels_render_without_paint_order(self):
        # regression: the white halo used to ride on the label's own
        # <text> via `paint-order="stroke"`. Renderers that do not
        # implement paint-order (e.g. Qt's QSvgRenderer) paint the white
        # stroke over the fill, so "да"/"нет" vanished from the drawing.
        svg = convert_to_svg("void f() { if (c) a(); b(); }")
        assert "paint-order" not in svg
        ns = {"s": "http://www.w3.org/2000/svg"}
        texts = ET.fromstring(svg).findall(".//s:text", ns)
        for label in ("да", "нет"):
            glyphs = [t for t in texts if t.text == label]
            assert len(glyphs) == 2, glyphs  # halo first, glyphs on top
            halo, text = glyphs
            assert (halo.get("x"), halo.get("y")) == (text.get("x"),
                                                     text.get("y"))
            assert halo.get("fill") == "none"
            assert halo.get("stroke") == "#ffffff"
            assert text.get("fill") == "#334155"
            assert text.get("stroke") is None

    def test_empty_program(self):
        root = ET.fromstring(convert_to_svg("// nothing"))
        assert root.tag.endswith("svg")
