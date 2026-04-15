from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse
import ifcopenshell
import ifcopenshell.util.element
import ifcopenshell.geom
import os
import html

app = FastAPI()

IFC_FILES = {
    "test": os.path.join("samples", "test.ifc"),
    "test2": os.path.join("samples", "test2.ifc"),
}


def load_ifc_model(file_key: str):
    if file_key not in IFC_FILES:
        raise ValueError(f"Unknown file key: {file_key}")

    file_path = IFC_FILES[file_key]

    if not os.path.exists(file_path):
        raise FileNotFoundError(f"IFC file not found: {file_path}")

    model = ifcopenshell.open(file_path)
    return model, file_path


def get_objects_from_model(model, file_label: str):
    objects = model.by_type("IfcObject")
    result = []

    for obj in objects:
        try:
            result.append(
                {
                    "file_label": file_label,
                    "express_id": obj.id(),
                    "type": obj.is_a(),
                    "name": getattr(obj, "Name", None) or "",
                    "global_id": getattr(obj, "GlobalId", None) or "",
                    "psets": ifcopenshell.util.element.get_psets(obj),
                }
            )
        except Exception as e:
            result.append(
                {
                    "file_label": file_label,
                    "express_id": "ERROR",
                    "type": "ERROR",
                    "name": "",
                    "global_id": "",
                    "psets": {"Error": {"message": str(e)}},
                }
            )

    return result


def format_psets_to_html(psets: dict) -> str:
    if not psets:
        return '<span class="muted">No properties</span>'

    parts = []

    for pset_name, props in psets.items():
        parts.append('<div class="pset-block">')
        parts.append(f'<div class="pset-title">{html.escape(str(pset_name))}</div>')

        if isinstance(props, dict) and props:
            parts.append('<table class="prop-table">')
            parts.append("<tr><th>Property</th><th>Value</th></tr>")

            for prop_name, value in props.items():
                value_text = html.escape(str(value))
                parts.append(
                    f"<tr><td>{html.escape(str(prop_name))}</td><td>{value_text}</td></tr>"
                )

            parts.append("</table>")
        else:
            parts.append('<div class="muted">No values</div>')

        parts.append("</div>")

    return "".join(parts)


def filter_objects(objects, ifc_type=None, global_id=None):
    filtered = objects

    if ifc_type:
        filtered = [obj for obj in filtered if obj["type"] == ifc_type]

    if global_id:
        search_value = global_id.strip().lower()
        filtered = [
            obj for obj in filtered
            if search_value in str(obj["global_id"]).lower()
        ]

    return filtered


def build_object_rows(objects):
    rows_html = []

    for index, obj in enumerate(objects, start=1):
        properties_html = format_psets_to_html(obj["psets"])

        row = f"""
        <tr>
            <td>{index}</td>
            <td>{html.escape(str(obj["file_label"]))}</td>
            <td>{html.escape(str(obj["express_id"]))}</td>
            <td>{html.escape(str(obj["type"]))}</td>
            <td>{html.escape(str(obj["name"]))}</td>
            <td>{html.escape(str(obj["global_id"]))}</td>
            <td>{properties_html}</td>
        </tr>
        """
        rows_html.append(row)

    return "".join(rows_html)


def get_candidate_products(model):
    candidates = []

    for obj in model.by_type("IfcProduct"):
        try:
            obj_type = obj.is_a()

            if obj_type in [
                "IfcOpeningElement",
                "IfcAnnotation",
                "IfcGrid",
                "IfcGridAxis",
                "IfcProject",
                "IfcSite",
            ]:
                continue

            global_id = getattr(obj, "GlobalId", None)
            if not global_id:
                continue

            candidates.append(obj)

        except Exception:
            continue

    return candidates


def get_bbox_for_element(element, settings):
    try:
        shape = ifcopenshell.geom.create_shape(settings, element)
        verts = shape.geometry.verts

        if not verts or len(verts) < 3:
            return None

        xs = verts[0::3]
        ys = verts[1::3]
        zs = verts[2::3]

        return {
            "min_x": min(xs),
            "min_y": min(ys),
            "min_z": min(zs),
            "max_x": max(xs),
            "max_y": max(ys),
            "max_z": max(zs),
        }
    except Exception:
        return None


def bboxes_intersect(b1, b2, tolerance=0.0):
    if b1 is None or b2 is None:
        return False

    return (
        b1["min_x"] <= b2["max_x"] + tolerance and
        b1["max_x"] >= b2["min_x"] - tolerance and
        b1["min_y"] <= b2["max_y"] + tolerance and
        b1["max_y"] >= b2["min_y"] - tolerance and
        b1["min_z"] <= b2["max_z"] + tolerance and
        b1["max_z"] >= b2["min_z"] - tolerance
    )


def compare_models_for_clashes(model1, model2, tolerance=0.0):
    settings = ifcopenshell.geom.settings()
    settings.set(settings.USE_WORLD_COORDS, True)

    elements1 = get_candidate_products(model1)
    elements2 = get_candidate_products(model2)

    model1_data = []
    for el1 in elements1:
        bbox1 = get_bbox_for_element(el1, settings)
        if bbox1 is not None:
            model1_data.append((el1, bbox1))

    model2_data = []
    for el2 in elements2:
        bbox2 = get_bbox_for_element(el2, settings)
        if bbox2 is not None:
            model2_data.append((el2, bbox2))

    clashes = []
    seen_pairs = set()

    for el1, bbox1 in model1_data:
        gid1 = getattr(el1, "GlobalId", "") or ""

        for el2, bbox2 in model2_data:
            gid2 = getattr(el2, "GlobalId", "") or ""

            pair_key = (gid1, gid2)
            if pair_key in seen_pairs:
                continue

            if bboxes_intersect(bbox1, bbox2, tolerance=tolerance):
                seen_pairs.add(pair_key)

                clashes.append(
                    {
                        "type_1": el1.is_a(),
                        "name_1": getattr(el1, "Name", "") or "",
                        "global_id_1": gid1,
                        "express_id_1": el1.id(),
                        "type_2": el2.is_a(),
                        "name_2": getattr(el2, "Name", "") or "",
                        "global_id_2": gid2,
                        "express_id_2": el2.id(),
                    }
                )

    return clashes


def build_base_styles():
    return """
    <style>
        body {
            font-family: Arial, sans-serif;
            margin: 20px;
            background: #f7f7f7;
            color: #222;
        }
        .page {
            max-width: 1700px;
            margin: 0 auto;
        }
        .container {
            max-width: 1100px;
            margin: 0 auto;
            background: white;
            padding: 30px;
            border-radius: 12px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.06);
        }
        .toolbar, .box {
            background: white;
            padding: 18px;
            border-radius: 10px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.05);
            margin-bottom: 20px;
        }
        h1 {
            margin-top: 0;
            margin-bottom: 10px;
        }
        h3 {
            margin-top: 0;
        }
        p {
            line-height: 1.6;
        }
        .info {
            margin-bottom: 15px;
            line-height: 1.8;
        }
        a.button, .top-link {
            display: inline-block;
            padding: 10px 16px;
            background: #f2f2f2;
            border: 1px solid #ccc;
            text-decoration: none;
            color: #000;
            border-radius: 6px;
            margin: 0 10px 10px 0;
        }
        a.button:hover, .top-link:hover {
            background: #e8e8e8;
        }
        .filter-links a {
            display: inline-block;
            margin: 6px 8px 0 0;
            text-decoration: none;
            color: #0b57d0;
        }
        .filter-links a:hover {
            text-decoration: underline;
        }
        .table-wrap {
            background: white;
            padding: 15px;
            border-radius: 10px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.05);
            overflow-x: auto;
        }
        table.main-table {
            border-collapse: collapse;
            width: 100%;
            table-layout: fixed;
            background: white;
        }
        .main-table th, .main-table td {
            border: 1px solid #ddd;
            padding: 10px;
            vertical-align: top;
            text-align: left;
            word-wrap: break-word;
        }
        .main-table th {
            background-color: #f2f2f2;
            position: sticky;
            top: 0;
            z-index: 1;
        }
        .main-table tr:hover {
            background: #fafafa;
        }
        .pset-block {
            border: 1px solid #e2e2e2;
            border-radius: 6px;
            padding: 8px;
            margin-bottom: 8px;
            background: #fcfcfc;
        }
        .pset-title {
            font-weight: bold;
            margin-bottom: 6px;
            color: #333;
        }
        table.prop-table {
            border-collapse: collapse;
            width: 100%;
            font-size: 12px;
        }
        .prop-table th, .prop-table td {
            border: 1px solid #ddd;
            padding: 6px;
            text-align: left;
            vertical-align: top;
        }
        .prop-table th {
            background: #f8f8f8;
            position: static;
        }
        .muted {
            color: #777;
            font-style: italic;
        }
        .badge {
            display: inline-block;
            padding: 4px 8px;
            border-radius: 999px;
            background: #eef3ff;
            border: 1px solid #cddcff;
            font-size: 12px;
        }
        input[type=text], select {
            width: 320px;
            max-width: 100%;
            padding: 8px 10px;
            border: 1px solid #ccc;
            border-radius: 6px;
        }
        button {
            padding: 8px 14px;
            border: 1px solid #ccc;
            background: #f2f2f2;
            border-radius: 6px;
            cursor: pointer;
        }
        button:hover {
            background: #e8e8e8;
        }
        .success {
            color: green;
            font-weight: bold;
        }
        .warning {
            color: #a15c00;
            font-weight: bold;
        }
        code {
            background: #f4f4f4;
            padding: 2px 6px;
            border-radius: 4px;
        }
    </style>
    """


@app.get("/", response_class=HTMLResponse)
def home():
    page = f"""
    <html>
        <head>
            <title>BIM MVP - Multi IFC Viewer</title>
            {build_base_styles()}
        </head>
        <body>
            <div class="container">
                <h1>BIM MVP - Multi IFC Viewer</h1>

                <p>
                    این نسخه می‌تواند دو فایل IFC را بخواند، عناصر را جدا یا با هم نمایش دهد،
                    جستجو بر اساس GlobalId انجام دهد و برخوردهای تقریبی بین دو مدل را هم بررسی کند.
                </p>

                <div style="margin-top:20px; margin-bottom:25px;">
                    <a class="button" href="/objects/?source=test">Show test.ifc</a>
                    <a class="button" href="/objects/?source=test2">Show test2.ifc</a>
                    <a class="button" href="/objects/?source=both">Show Both Files</a>
                    <a class="button" href="/compare-clashes/">Compare test.ifc vs test2.ifc</a>
                </div>

                <div class="box">
                    <h3>Search by GlobalId</h3>
                    <form action="/search/" method="get">
                        <p>
                            <label for="source">Choose source:</label><br><br>
                            <select name="source" id="source">
                                <option value="both">Both files</option>
                                <option value="test">test.ifc</option>
                                <option value="test2">test2.ifc</option>
                            </select>
                        </p>
                        <p>
                            <label for="global_id">GlobalId:</label><br><br>
                            <input type="text" name="global_id" id="global_id" placeholder="Enter GlobalId..." required>
                        </p>
                        <button type="submit">Search</button>
                    </form>
                </div>

                <div class="box">
                    <h3>Available files</h3>
                    <p><code>samples/test.ifc</code></p>
                    <p><code>samples/test2.ifc</code></p>
                </div>

                <div class="box">
                    <h3>Important note about clash detection</h3>
                    <p>
                        مقایسه برخوردها در این نسخه به‌صورت تقریبی و بر اساس Bounding Box انجام می‌شود.
                        این روش برای MVP مناسب است، ولی Clash Detection حرفه‌ای و نهایی نیست.
                    </p>
                </div>
            </div>
        </body>
    </html>
    """
    return page


@app.get("/objects/", response_class=HTMLResponse)
def show_ifc_objects(
    source: str = Query(default="both"),
    ifc_type: str = Query(default=None),
    global_id: str = Query(default=None),
):
    try:
        all_objects = []
        loaded_files = []

        if source in ["test", "both"]:
            model1, path1 = load_ifc_model("test")
            all_objects.extend(get_objects_from_model(model1, "test.ifc"))
            loaded_files.append(path1)

        if source in ["test2", "both"]:
            model2, path2 = load_ifc_model("test2")
            all_objects.extend(get_objects_from_model(model2, "test2.ifc"))
            loaded_files.append(path2)

        if source not in ["test", "test2", "both"]:
            raise ValueError("source must be one of: test, test2, both")

        filtered_objects = filter_objects(
            all_objects,
            ifc_type=ifc_type,
            global_id=global_id,
        )

        rows_html = build_object_rows(filtered_objects)

        source_label = {
            "test": "test.ifc",
            "test2": "test2.ifc",
            "both": "test.ifc + test2.ifc",
        }.get(source, source)

        filter_type_label = ifc_type if ifc_type else "All types"
        filter_global_label = global_id if global_id else "No GlobalId filter"

        html_page = f"""
        <html>
            <head>
                <title>IFC Objects Table</title>
                {build_base_styles()}
            </head>
            <body>
                <div class="page">
                    <a class="top-link" href="/">Back</a>

                    <div class="toolbar">
                        <h1>IFC Objects Table</h1>

                        <div class="info">
                            <strong>Source:</strong> <span class="badge">{html.escape(source_label)}</span><br>
                            <strong>Loaded files:</strong> {html.escape(", ".join(loaded_files))}<br>
                            <strong>Type filter:</strong> <span class="badge">{html.escape(filter_type_label)}</span><br>
                            <strong>GlobalId filter:</strong> <span class="badge">{html.escape(filter_global_label)}</span><br>
                            <strong>Total objects shown:</strong> {len(filtered_objects)}
                        </div>

                        <div class="filter-links">
                            <strong>Sources:</strong><br>
                            <a href="/objects/?source=test">test.ifc</a>
                            <a href="/objects/?source=test2">test2.ifc</a>
                            <a href="/objects/?source=both">Both</a>
                        </div>

                        <div class="filter-links" style="margin-top:10px;">
                            <strong>Quick type filters:</strong><br>
                            <a href="/objects/?source={html.escape(source)}">All</a>
                            <a href="/objects/?source={html.escape(source)}&ifc_type=IfcWall">IfcWall</a>
                            <a href="/objects/?source={html.escape(source)}&ifc_type=IfcDoor">IfcDoor</a>
                            <a href="/objects/?source={html.escape(source)}&ifc_type=IfcWindow">IfcWindow</a>
                            <a href="/objects/?source={html.escape(source)}&ifc_type=IfcSpace">IfcSpace</a>
                            <a href="/objects/?source={html.escape(source)}&ifc_type=IfcSlab">IfcSlab</a>
                            <a href="/objects/?source={html.escape(source)}&ifc_type=IfcColumn">IfcColumn</a>
                            <a href="/objects/?source={html.escape(source)}&ifc_type=IfcBeam">IfcBeam</a>
                        </div>

                        <div style="margin-top:14px;">
                            <form action="/search/" method="get">
                                <input type="hidden" name="source" value="{html.escape(source)}">
                                <input type="text" name="global_id" placeholder="Search by GlobalId...">
                                <button type="submit">Search</button>
                            </form>
                        </div>

                        <div style="margin-top:14px;">
                            <input
                                type="text"
                                id="tableSearch"
                                placeholder="Search in visible table..."
                                onkeyup="filterTable()"
                            />
                        </div>
                    </div>

                    <div class="table-wrap">
                        <table class="main-table" id="objectsTable">
                            <thead>
                                <tr>
                                    <th style="width: 60px;">#</th>
                                    <th style="width: 120px;">File</th>
                                    <th style="width: 90px;">Express ID</th>
                                    <th style="width: 140px;">Type</th>
                                    <th style="width: 180px;">Name</th>
                                    <th style="width: 180px;">GlobalId</th>
                                    <th>Properties</th>
                                </tr>
                            </thead>
                            <tbody>
                                {rows_html}
                            </tbody>
                        </table>
                    </div>
                </div>

                <script>
                    function filterTable() {{
                        const input = document.getElementById("tableSearch");
                        const filter = input.value.toLowerCase();
                        const table = document.getElementById("objectsTable");
                        const tr = table.getElementsByTagName("tr");

                        for (let i = 1; i < tr.length; i++) {{
                            const rowText = tr[i].innerText.toLowerCase();
                            tr[i].style.display = rowText.includes(filter) ? "" : "none";
                        }}
                    }}
                </script>
            </body>
        </html>
        """
        return html_page

    except Exception as e:
        return f"""
        <html>
            <head>{build_base_styles()}</head>
            <body>
                <div class="container">
                    <h2 style="color:red;">Error</h2>
                    <pre>{html.escape(str(e))}</pre>
                </div>
            </body>
        </html>
        """


@app.get("/search/", response_class=HTMLResponse)
def search_by_global_id(
    global_id: str = Query(...),
    source: str = Query(default="both"),
):
    return show_ifc_objects(source=source, global_id=global_id)


@app.get("/compare-clashes/", response_class=HTMLResponse)
def compare_clashes(
    tolerance: float = Query(default=0.0)
):
    try:
        model1, path1 = load_ifc_model("test")
        model2, path2 = load_ifc_model("test2")

        clashes = compare_models_for_clashes(model1, model2, tolerance=tolerance)

        rows = []
        for i, clash in enumerate(clashes, start=1):
            rows.append(
                f"""
                <tr>
                    <td>{i}</td>
                    <td>{html.escape(str(clash["type_1"]))}</td>
                    <td>{html.escape(str(clash["name_1"]))}</td>
                    <td>{html.escape(str(clash["global_id_1"]))}</td>
                    <td>{html.escape(str(clash["express_id_1"]))}</td>
                    <td>{html.escape(str(clash["type_2"]))}</td>
                    <td>{html.escape(str(clash["name_2"]))}</td>
                    <td>{html.escape(str(clash["global_id_2"]))}</td>
                    <td>{html.escape(str(clash["express_id_2"]))}</td>
                </tr>
                """
            )

        if clashes:
            result_html = f"""
            <div class="table-wrap">
                <table class="main-table" id="clashTable">
                    <thead>
                        <tr>
                            <th style="width:60px;">#</th>
                            <th style="width:130px;">Type 1</th>
                            <th style="width:160px;">Name 1</th>
                            <th style="width:220px;">GlobalId 1</th>
                            <th style="width:110px;">Express ID 1</th>
                            <th style="width:130px;">Type 2</th>
                            <th style="width:160px;">Name 2</th>
                            <th style="width:220px;">GlobalId 2</th>
                            <th style="width:110px;">Express ID 2</th>
                        </tr>
                    </thead>
                    <tbody>
                        {''.join(rows)}
                    </tbody>
                </table>
            </div>
            """
        else:
            result_html = """
            <div class="box">
                <p class="success">No clashes found between test.ifc and test2.ifc</p>
            </div>
            """

        html_page = f"""
        <html>
            <head>
                <title>IFC Clash Comparison</title>
                {build_base_styles()}
            </head>
            <body>
                <div class="page">
                    <a class="top-link" href="/">Back</a>

                    <div class="toolbar">
                        <h1>IFC Clash Comparison</h1>

                        <div class="info">
                            <strong>Model 1:</strong> <span class="badge">{html.escape(path1)}</span><br>
                            <strong>Model 2:</strong> <span class="badge">{html.escape(path2)}</span><br>
                            <strong>Tolerance:</strong> <span class="badge">{tolerance}</span><br>
                            <strong>Total clashes found:</strong> <span class="badge">{len(clashes)}</span>
                        </div>

                        <div style="margin-top:14px;">
                            <form action="/compare-clashes/" method="get">
                                <label for="tolerance"><strong>Run compare with tolerance:</strong></label><br><br>
                                <input type="text" id="tolerance" name="tolerance" value="{html.escape(str(tolerance))}" placeholder="0.0">
                                <button type="submit">Run Compare</button>
                            </form>
                        </div>

                        <div style="margin-top:14px;">
                            <input
                                type="text"
                                id="clashSearch"
                                placeholder="Search in clash table..."
                                onkeyup="filterClashTable()"
                            />
                        </div>
                    </div>

                    {result_html}
                </div>

                <script>
                    function filterClashTable() {{
                        const input = document.getElementById("clashSearch");
                        const filter = input.value.toLowerCase();
                        const table = document.getElementById("clashTable");

                        if (!table) {{
                            return;
                        }}

                        const tr = table.getElementsByTagName("tr");

                        for (let i = 1; i < tr.length; i++) {{
                            const rowText = tr[i].innerText.toLowerCase();
                            tr[i].style.display = rowText.includes(filter) ? "" : "none";
                        }}
                    }}
                </script>
            </body>
        </html>
        """

        return html_page

    except Exception as e:
        return f"""
        <html>
            <head>{build_base_styles()}</head>
            <body>
                <div class="container">
                    <h2 style="color:red;">Error in clash comparison</h2>
                    <pre>{html.escape(str(e))}</pre>
                    <p class="warning">
                        اگر این خطا مربوط به geometry باشد، احتمال دارد بعضی اجزای IfcOpenShell geom
                        یا پشتیبانی هندسی محیط فعلی کامل نباشد.
                    </p>
                </div>
            </body>
        </html>
        """
