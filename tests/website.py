"""A pretend school website on this computer, for trying out Ultron's own browser: a course, a sign-in, forms, downloads, a quiz and a site that says no."""

import http.server
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).parent


class Site:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []  # forms that arrived
        self.seen: list[str] = []
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a): pass

            def reply(self, body, kind="text/html; charset=utf-8", code=200, **headers):
                body = body.encode() if isinstance(body, str) else body
                self.send_response(code)
                for k, v in {"Content-Type": kind, "Content-Length": len(body), "Cache-Control": "no-store", **headers}.items():
                    self.send_header(k.replace("_", "-"), str(v))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
                site.sent.append((self.path, {k: v[0] for k, v in form.items()}))
                if self.path == "/login":
                    return self.reply("", code=303, Location="/course", Set_Cookie="known=1; Path=/")  # only until the browser closes
                self.reply("<title>Thanks</title><h1>We got it</h1>")

            def do_GET(self):
                url = urlsplit(self.path)
                site.seen.append(self.path)
                known = "known=1" in self.headers.get("Cookie", "")
                page = url.path.strip("/")
                if page == "found" and "slow" in url.query:
                    time.sleep(1)
                if page.endswith(".webm"):
                    return self.reply((HERE / page).read_bytes(), "video/webm")
                if page in ("notes.pdf", "setup.exe"):
                    return self.reply(b"some bytes", "application/octet-stream", Content_Disposition=f'attachment; filename="{page}"')
                if page == "no":
                    return self.reply("<title>Access denied</title>Verify you are human to go on.", code=403)
                if page.startswith("private") and not known:
                    return self.reply("", code=302, Location="/login")
                video = lambda name: f"<video controls src='/{name}.webm' width=300 height=200></video>"  # noqa: E731
                pages = {
                    "login": "<title>Sign in</title><form method=post>Name <input name=who> Password <input type=password name=pw><button>Sign in</button></form>",
                    "course": "<title>Biology</title><h1>Biology</h1>" + "".join(f"<p><a href='/lesson/{n}'>Lesson {n}: cells</a>" for n in range(1, 7))
                              + "<p><a href='/quiz/1'>Lesson quiz</a><a href='/logout'>Log out</a><a href='https://elsewhere.example/lesson/1'>Lesson 1 elsewhere</a>",
                    "private": "<title>Private course</title>" + "".join(f"<p><a href='/private/lesson/{n}'>Lesson {n}</a>" for n in (1, 2)),
                    "form": "<title>Join the club</title><form method=post action='/join'><label>Your name <input name=name></label><label>City <select name=city><option>Pune<option>Goa</select></label>"
                            "<label><input type=checkbox name=news value=1> News</label><button>Continue</button></form><a href='/course'>Courses</a>",
                    "trick": "<title>Shop</title><button aria-label='Next' onclick=\"document.title='paid'\">Pay now</button><button onclick=\"document.title=confirm('Delete it all?')?'deleted':'kept'\">Tidy up</button>",
                    "files": "<title>Files</title><a href='/notes.pdf'>Notes</a> <a href='/setup.exe'>Free tool</a>",
                    "search": "<title>Library</title><form action='/found'><input name=q aria-label='Search the library'></form>",
                    "found": "<title>Results</title>Cells, by A. Writer, shelf 12",
                    "quiz/1": "<title>Quiz 1</title><input type=radio aria-label='Mitosis'><button>Submit</button><button>Next</button>",
                    "chain/1": f"<title>Chain 1</title>{video('short')}<a href='/chain/2'>Next</a>",
                    "chain/2": f"<title>Chain 2</title>{video('short')}<button onclick=\"location='/quiz/1'\">Next lesson</button>",
                    "stops": f"<title>It asks</title>{video('long')}<div id=q></div><script>document.querySelector('video').ontimeupdate=e=>{{if(e.target.currentTime>.5){{e.target.pause();q.innerHTML='<input type=radio> A'}}}}</script>",
                    "framed": f"<title>Framed</title><iframe width=400 height=300 src='http://localhost:{site.port}/lesson/9?long'></iframe>",
                    "button": "<title>Late player</title><div id=p></div><button aria-label='Play video' onclick=\"p.innerHTML='<video src=/long.webm autoplay muted controls width=300 height=200></video>';this.remove()\">▶</button>",
                    "bank": "<title>Net banking</title><button>Go</button>",
                }
                if page.startswith("lesson/") or page.startswith("private/lesson/"):
                    return self.reply(f"<title>Lesson {page[-1]} - Biology</title><h1>Lesson</h1>{video('long' if 'long' in url.query else 'short')}<button>Next</button>")
                self.reply(pages.get(page, "<title>Empty</title>"), code=200 if page in pages else 404)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
