"""Generate files in memory, exclusively from the selected, persisted observations."""
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
import math
import zipfile
import textwrap

from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
import xlsxwriter
from reportlab.lib.utils import ImageReader

FONTS = [str(Path(__file__).parent / "static" / "airakit" / f"Inter_18pt-{w}.ttf")
         for w in ("Regular", "Bold")]
for i, path in enumerate(FONTS):
    pdfmetrics.registerFont(TTFont(f"Inter{i}", path))
PURPLE, INK, MUTED, LINE = "#6945ed", "#201e35", "#615f77", "#e6e4f0"
WIDTH, HEIGHT = 1000, 780
PER_PAGE = 6


def number(value):
    return "—" if value is None else f"{value:,}".replace(",", ".")


def date(stamp, pattern="%d/%m/%Y"):
    return datetime.fromisoformat(stamp).strftime(pattern)


def scope(data):
    channel = next(c for c in data["channels"] if c["id"] == data["channel"])
    video = next((v for v in data["catalog"] if v["id"] == data["video"]), None)
    name = channel["title"] + ("  /  " + video["title"] if video else "")
    source = "Demonstração • dados fictícios" if data["demo"] else "YouTube Data API v3"
    return name, f"{date(data['start'])} a {date(data['end'])}   •   {source}   •   {data['zone']}"


class Page:
    """Same coordinates for a vector PDF and a 2x PNG."""
    def __init__(self, pdf=None):
        self.pdf = pdf
        if not pdf:
            self.image = Image.new("RGB", (WIDTH*2, HEIGHT*2), "white")
            self.draw = ImageDraw.Draw(self.image)

    def text(self, x, y, label, size=14, color=INK, bold=False, limit=920, right=False):
        label = " ".join(str(label).split())
        font = f"Inter{int(bold)}"
        def width(s):
            return pdfmetrics.stringWidth(s, font, size)
        if width(label) > limit:
            label = label[:int(limit / size * 2)]
            while label and width(label+"…") > limit:
                label = label[:-1]
            label += "…"
        if right:
            x -= width(label)
        if self.pdf:
            self.pdf.setFont(font, size)
            self.pdf.setFillColor(HexColor(color))
            self.pdf.drawString(x, HEIGHT-y, label)
        else:
            self.draw.text((x*2, y*2), label, color, font=ImageFont.truetype(FONTS[int(bold)], size*2), anchor="ls")

    def rect(self, x, y, w, h, color, radius=0):
        if self.pdf:
            self.pdf.setFillColor(HexColor(color))
            self.pdf.roundRect(x, HEIGHT-y-h, w, h, radius, fill=1, stroke=0)
        else:
            self.draw.rounded_rectangle((x*2, y*2, (x+w)*2, (y+h)*2), radius*2, fill=color)

    def line(self, a, b):
        if self.pdf:
            self.pdf.setLineWidth(2.6)
            self.pdf.setStrokeColor(HexColor(PURPLE))
            self.pdf.line(a[0], HEIGHT-a[1], b[0], HEIGHT-b[1])
        else:
            self.draw.line([tuple(2*i for i in p) for p in (a, b)], PURPLE, 5)


def draw_page(p, d, metric, page=0, total=1, png=False):
    label = d["labels"]
    title, caption = scope(d)
    p.rect(0, 0, WIDTH, 7, PURPLE)
    p.text(40, 50, "Channelfy", 21, PURPLE, True)
    p.text(960, 49, caption, 13, MUTED, right=True)
    p.text(40, 94, title, 26, INK, True)
    for i, k in enumerate(d["metrics"]):
        x = 40+i*311
        p.rect(x, 118, 298, 83, "#f5f3ff", 11)
        p.text(x+18, 145, label[k], 14, MUTED)
        p.text(x+18, 182, number(d["latest"][k]), 26, INK, True, 265)
    p.text(40, 240, label[metric] + " • total acumulado", 17, INK, True)
    unit = "hora" if d["start"] == d["end"] else "dia"
    p.text(960, 239, f"Última coleta por {unit}", 13, MUTED, right=True)
    series = d["series"]
    fmt = "%H:%M" if unit == "hora" else "%d/%m"
    vals = [s[metric] for s in series if s[metric] is not None]
    if vals:
        low, high = min(vals), max(vals)
        step = max(1, math.ceil((high-low)/4))
        low = max(0, low-step*2) if low == high else low
        for i in range(5):
            p.rect(165, 412-i*37, 770, 1, LINE)
            p.text(150, 417-i*37, number(low+i*step), 12, MUTED, right=True)
        first = datetime.fromisoformat(d["start"])
        hourly = unit == "hora"
        slots = 24 if hourly else (datetime.fromisoformat(d["end"])-first).days+1
        for i in sorted({round(j*(slots-1)/6) for j in range(7)}):
            when = first + (timedelta(hours=i) if hourly else timedelta(days=i))
            p.text(148+770*i/(slots-1), 436, when.strftime(fmt), 12, MUTED)
        last, previous = None, None
        for point in series:
            at = datetime.fromisoformat(point["at"])
            offset = at.hour if hourly else (at.date()-first.date()).days
            x = 165 + 770*offset/(slots-1)
            if previous is not None and offset > previous+1:
                last = None
            previous = offset
            if point[metric] is None:
                last = None
                continue
            y = 412-(point[metric]-low)/step*37
            if last:
                p.line(last, (x, y))
            p.rect(x-3.5, y-3.5, 7, 7, PURPLE, 3.5)
            last = (x, y)
    else:
        p.text(40, 340, "Métrica indisponível nesse período.", color=MUTED)
    video = bool(d["video"])
    rows = list(reversed(series)) if video else d["videos"]
    p.text(40, 485, ("Coletas por "+unit if video else "Vídeos por visualizações") +
           (f" • até {PER_PAGE} destaques" if png and len(rows)>PER_PAGE else ""), 17, INK, True)
    p.rect(40, 499, 920, 32, "#f6f6fa", 5)
    p.text(52, 520, "Data da coleta" if video else "Vídeo", 12, MUTED, True)
    if not video:
        p.text(520, 520, "Coleta", 12, MUTED, True, right=True)
    cols = [(665, "views"), (787, "likes"), (948, "comments")]
    for x, k in cols:
        p.text(x, 520, label[k], 12, MUTED, True, right=True)
    for i, row in enumerate(rows[page*PER_PAGE:(page+1)*PER_PAGE]):
        y = 553+i*32
        p.text(52, y, date(row["at"], "%d/%m/%Y %H:%M") if video else row["title"], 13, limit=362)
        if not video:
            p.text(520, y, date(row["at"], "%d/%m %H:%M"), 12, MUTED, right=True)
        for x, k in cols:
            p.text(x, y, number(row[k]), 13, right=True, limit=134)
        p.rect(40, y+12, 920, 1, LINE)
    if not rows:
        p.text(52, 570, "Sem vídeos coletados no período.", color=MUTED)
    p.text(40, 751, "Última coleta em "+date(d["latest"]["at"], "%d/%m/%Y às %H:%M")+
           "    •    — indica valor indisponível", 12, MUTED)
    p.text(960, 751, f"{page+1} / {total}", 12, MUTED, right=True)


def pdf(d, metric):
    out = BytesIO()
    doc = canvas.Canvas(out, pagesize=(WIDTH, HEIGHT))
    doc.setTitle("Channelfy • Desempenho")
    total = max(1, math.ceil(len(d["series"] if d["video"] else d["videos"])/PER_PAGE))
    for i in range(total):
        draw_page(Page(doc), d, metric, i, total)
        doc.showPage()
    if "discussion" in d:
        comment_pages(doc, d)
    doc.save()
    return out.getvalue()


def png(d, metric):
    out = BytesIO()
    p = Page()
    draw_page(p, d, metric, png=True)
    p.image.save(out, "PNG")
    return out.getvalue()


def xlsx(d, metric):
    out = BytesIO()
    with xlsxwriter.Workbook(out, {"in_memory": True, "strings_to_formulas": False,
                                   "strings_to_urls": False}) as wb:
        title = wb.add_format(dict(bold=True, font_size=16, font_color="white", bg_color=PURPLE, valign="vcenter"))
        note = wb.add_format(dict(font_color=MUTED, valign="vcenter", bg_color="#F5F3FF"))
        heading = wb.add_format(dict(bold=True, font_color="white", bg_color=INK, valign="vcenter"))
        stamp = wb.add_format(dict(num_format="dd/mm/yyyy hh:mm:ss", align="left", valign="vcenter"))
        text = wb.add_format(dict(valign="vcenter"))
        wrapped = wb.add_format(dict(text_wrap=True, valign="vcenter"))
        integer = wb.add_format(dict(num_format="#,##0", valign="vcenter"))
        name, caption = scope(d)
        names = {v["id"]: v["title"] for v in d["catalog"]}
        for is_video, sheet, keys in [(False, "Canal", ("views","subscribers","uploads")),
                                      (True, "Vídeos", ("views","likes","comments"))]:
            if not is_video and d["video"]:
                continue
            ws = wb.add_worksheet(sheet)
            ws.hide_gridlines(2)
            ws.freeze_panes(4, 1)
            ws.set_zoom(90)
            ws.set_row(0, 32)
            ws.set_row(1, 23)
            ws.set_row(3, 23)
            ws.merge_range("A1:F1", "  Channelfy   /   "+name[:68], title)
            ws.merge_range("A2:F2", "  "+caption+"    •    Células vazias indicam dados indisponíveis", note)
            ws.set_column(0, 0, 25)
            ws.set_column(1, 1, 32)
            ws.set_column(2, 2, 56)
            ws.set_column(3, 5, 21)
            ws.write_row(3, 0, ["Coleta", "ID do YouTube", sheet, *[d["labels"][k] for k in keys]], heading)
            n = 4
            for row in d["observations"]:
                if bool(row["video"]) != is_video:
                    continue
                ws.write_datetime(n, 0, datetime.fromisoformat(row["at"]).replace(tzinfo=None), stamp)
                content = names.get(row["video"], name)
                ws.set_row(n, 19*max(1, math.ceil(len(content)/44)))
                ws.write_string(n, 1, row["video"] or d["channel"], text)
                ws.write_string(n, 2, content, wrapped)
                for col, k in enumerate(keys, 3):
                    ws.write(n, col, row[k], integer)
                n += 1
            ws.autofilter(3, 0, max(4, n-1), 5)
        if "discussion" in d:
            comment_sheet(wb, d)
    return out.getvalue()


FORMATS = {"pdf": (pdf, "application/pdf"), "png": (png, "image/png"),
           "xlsx": (xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


def comment_sheet(wb, data):
    ws = wb.add_worksheet("Comentários")
    ws.hide_gridlines(2)
    ws.freeze_panes(4, 1)
    ws.set_zoom(85)
    head = wb.add_format(dict(bold=True, font_color="white", bg_color=INK, valign="vcenter"))
    title = wb.add_format(dict(bold=True, font_color="white", bg_color=PURPLE, font_size=15, valign="vcenter"))
    rows = data["discussion"]
    ws.set_row(0, 31)
    ws.set_row(3, 24)
    ws.merge_range("A1:I1", f"  Channelfy   /   Comentários e respostas   •   {number(len(rows))} registros", title)
    ws.merge_range("A2:I2", "Mensagens salvas dos vídeos com coleta no período   •   "+scope(data)[1])
    ws.write_row(3, 0, ["Conversa", "Tipo", "Autor", "Publicação", "Texto", "Vídeo", "ID do vídeo",
                        "ID da mensagem", "ID do comentário original"], head)
    for i, width in enumerate([13,18,30,24,78,48,20,56,42]):
        ws.set_column(i, i, width)
    names = {v["id"]:v["title"] for v in data["catalog"]}
    styles = {}
    for reply in (False, True):
        base = dict(valign="top",text_wrap=True,bg_color="#ffffff" if reply else "#f3f1ff")
        styles[reply] = (wb.add_format(base), wb.add_format({**base,"font_color":PURPLE,"bold":True}),
                         wb.add_format({**base,"num_format":"dd/mm/yyyy hh:mm:ss"}))
    n = 4
    for m in rows:
        reply = bool(m["parent"])
        normal, tag, stamp = styles[reply]
        # Break exceptionally long comments into readable rows below Excel's row-height limit.
        parts = []
        for line in (m["content"] or "").splitlines() or [""]:
            parts.extend(textwrap.wrap(line, 58, replace_whitespace=False, drop_whitespace=False) or [""])
        for i in range(0, len(parts), 16):
            lines = parts[i:i+16]
            ws.set_row(n, max(64, 20*len(lines)+8))
            ws.write_number(n, 0, m["thread"], tag)
            kind = "Resposta" if reply else "Comentário"
            ws.write_string(n, 1, kind + (" (cont.)" if i else ""), tag)
            ws.write_string(n, 2, m["author"] or "Sem autor", normal)
            ws.write_datetime(n, 3, datetime.fromisoformat(m["published"]).replace(tzinfo=None), stamp)
            content = m["content"] if len(parts) <= 16 else "\n".join(lines)
            for col, value in enumerate([content or "", names[m["video"]], m["video"], m["id"], m["parent"] or ""], 4):
                ws.write_string(n, col, value, normal)
            n += 1
    if not rows:
        ws.write_string(4, 0, "Nenhum comentário salvo.")
    ws.autofilter(3, 0, max(4,n-1), 8)


def comment_pages(doc, data):
    titles = {v["id"]:v["title"] for v in data["catalog"]}
    page = Page(doc)
    y, index, current = 780, 0, None
    rows = data["discussion"]

    def start_page():
        nonlocal y, index, current
        if index:
            doc.showPage()
        index += 1
        current, y = None, 105
        page.rect(0,0,WIDTH,7,PURPLE)
        page.text(40,48,"Comentários e respostas",23,PURPLE,True)
        page.text(960,46,f"Anexo   /   {index}",13,MUTED,right=True)
        page.text(40,76,scope(data)[1],13,MUTED)
        page.text(40,750,"Mensagens salvas dos vídeos com coleta no período, independentemente da data de publicação.",12,MUTED)

    if not rows:
        start_page()
        page.text(40,135,"Nenhum comentário salvo.")
    for m in rows:
        reply = bool(m["parent"])
        x = 86 if reply else 50
        lines = []
        for line in (m["content"] or "").splitlines() or [""]:
            lines.extend(textwrap.wrap(line, 100 if reply else 108) or [""])
        # Rewrap unusually wide strings to avoid trimming long links or unbroken words.
        wrapped = []
        for line in lines:
            for fragment in simpleSplit(line,"Inter0",13,950-x) or [""]:
                while pdfmetrics.stringWidth(fragment,"Inter0",13)>950-x:
                    wrapped.append(fragment[:48])
                    fragment = fragment[48:]
                wrapped.append(fragment)
        i = 0
        while i < len(wrapped):
            if y + (36 if current!=m["video"] else 0) + 62 > 722:
                start_page()
            if current != m["video"]:
                current = m["video"]
                page.rect(40,y-14,920,29,"#f3f1ff",5)
                page.text(50,y+5,titles[current],14,INK,True,890)
                y += 36
            count = min(len(wrapped)-i, (722-y-30)//18)
            label = "Resposta" if reply else "Comentário"
            label += " (continuação)" if i else ""
            page.text(x,y,f"{m['thread']}  •  {label}   /   {m['author'] or 'Sem autor'}",13,
                      PURPLE if reply else INK,True,640)
            page.text(950,y,date(m["published"],"%d/%m/%Y  %H:%M"),12,MUTED,right=True)
            if reply:
                page.rect(x-17,y-10,2,26+18*count,"#cfc6fa")
            for j, line in enumerate(wrapped[i:i+count]):
                page.text(x,y+21+18*j,line,13,limit=950-x)
            i += count
            y += 37+18*count
    doc.showPage()


def png_bundle(data, metric):
    out, sheet = BytesIO(), BytesIO()
    with xlsxwriter.Workbook(sheet, {"in_memory":True}) as wb:
        comment_sheet(wb, data)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("resumo.png", png(data, metric))
        bundle.writestr("comentarios.xlsx", sheet.getvalue())
    return out.getvalue()


def comparison(d, videos, fmt):
    if any(v.get("external") for v in videos):
        caption = "YouTube • Dados de links consultados na exportação. Consulte a data de cada leitura."
    else:
        _, caption = scope(d)
    creators = {v["creator"] for v in videos}
    name = next(iter(creators)) if len(creators)==1 else "Vários canais"
    keys = ("views","likes","comments")
    out = BytesIO()
    if fmt == "xlsx":
        with xlsxwriter.Workbook(out, {"in_memory":True,"strings_to_formulas":False,
                                        "strings_to_urls":False}) as wb:
            ws = wb.add_worksheet("Comparação")
            ws.hide_gridlines(2)
            ws.freeze_panes(4,1)
            ws.set_column(0,0,25)
            ws.set_column(1,len(videos),42)
            head = wb.add_format(dict(bold=True,bg_color=PURPLE,font_color="white",valign="vcenter",text_wrap=True))
            stat = wb.add_format(dict(num_format="#,##0",valign="vcenter",align="center"))
            text = wb.add_format(dict(valign="vcenter",align="center"))
            ws.merge_range(0,0,0,len(videos),"Channelfy    /    "+name,head)
            ws.merge_range(1,0,1,len(videos),caption)
            ws.set_row(0,32)
            ws.set_row(3,86)
            if any(v.get("picture") for v in videos):
                ws.set_row(10,115)
                ws.write(10,0,"Miniatura",head)
            ws.write_column(3,0,["Vídeo","ID","Publicação","Última leitura",*[d["labels"][k] for k in keys]],head)
            for i in range(4,10):
                ws.set_row(i,28)
            for i,v in enumerate(videos,1):
                if v.get("picture"):
                    ws.insert_image(10,i,"miniatura.jpg",{"image_data":BytesIO(v["picture"]),
                                                         "x_offset":18,"y_offset":4,
                                                         "x_scale":0.8,"y_scale":0.8})
                ws.write_string(3,i,v["creator"]+" • "+v["title"],head)
                ws.write_column(4,i,[v["id"],date(v["published"]) if v["published"] else "—",
                                     date(v["at"],"%d/%m/%Y %H:%M")],text)
                ws.write_column(7,i,[v[k] if v[k] is not None else "—" for k in keys],stat)
        return out.getvalue()
    doc = canvas.Canvas(out,pagesize=(WIDTH,HEIGHT)) if fmt=="pdf" else None
    if not doc:
        image = Image.new("RGB", (WIDTH*2, HEIGHT*2*((len(videos)+3)//4)), "white")
    for offset in range(0,len(videos),4):
        batch = videos[offset:offset+4]
        p = Page(doc)
        p.rect(0,0,WIDTH,7,PURPLE)
        p.text(40,55,"Channelfy   /   Comparação de vídeos",22,PURPLE,True)
        p.text(40,97,name,25,INK,True)
        p.text(40,126,caption,14,MUTED)
        w = 920/len(batch)
        for i,v in enumerate(batch):
            x = 40+i*w
            p.rect(x,160,w-10,550,"#f5f3ff",12)
            p.text(x+14,193,v["id"],13,PURPLE,True)
            if v.get("picture"):
                if doc:
                    doc.drawImage(ImageReader(BytesIO(v["picture"])), x+14, HEIGHT-312,192,108)
                else:
                    with Image.open(BytesIO(v["picture"])) as img:
                        p.image.paste(img.resize((384,216)),(int((x+14)*2),408))
            for j,line in enumerate(simpleSplit(v["creator"]+" • "+v["title"],"Inter1",13,w-40)[:6]):
                p.text(x+14,333+j*15,line,13,INK,True,w-38)
            published = date(v["published"]) if v.get("published") else "—"
            p.text(x+14,433,"Publicação • "+published,12,MUTED)
            p.text(x+14,451,"Coleta de "+date(v["at"],"%d/%m às %H:%M"),12,MUTED)
            for j,k in enumerate(keys):
                y=483+j*78
                p.text(x+14,y,d["labels"][k],14,MUTED)
                p.text(x+14,y+32,number(v[k]),18,INK,True,w-33)
                p.rect(x+14,y+46,w-40,6,LINE,3)
                peak = max([1]+[r[k] or 0 for r in videos])
                if v[k]:
                    p.rect(x+14,y+46,(w-40)*v[k]/peak,6,PURPLE,2)
        p.text(40,750,"Totais na data de cada leitura. O traço indica um valor indisponível.",13,MUTED)
        if doc:
            doc.showPage()
        else:
            image.paste(p.image,(0,offset//4*HEIGHT*2))
    if doc:
        doc.save()
    else:
        image.save(out,"PNG")
    return out.getvalue()
