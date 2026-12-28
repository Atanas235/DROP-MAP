import io
import math
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import requests
from PIL import Image, ImageDraw, ImageTk

MAP_API_URL = "https://fortnite-api.com/images/map_en.png"
MAP_SIZE_METERS = 2500.0  # Approximate playable island width in meters
CANVAS_SIZE = 760

# Physics approximations (in meters and m/s)
BUS_SPEED = 78.0
FREEFALL_SPEED_H = 27.0
GLIDER_SPEED_H = 18.0


class FortniteDropCalc:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Fortnite Drop Calculator — Live Map")
        self.root.configure(bg="#11131a")
        self.root.resizable(False, False)

        # State
        self.points = []  # [bus_start, bus_end, target]
        self.map_image_pil = None
        self.map_photo = None
        self.deploy_offset_m = tk.DoubleVar(value=320.0)  # Distance before target to pull glider

        self._build_ui()
        self._load_map_async()

    def _build_ui(self):
        main_frame = tk.Frame(self.root, bg="#11131a", padx=12, pady=12)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # Left: Map Canvas
        self.canvas = tk.Canvas(
            main_frame,
            width=CANVAS_SIZE,
            height=CANVAS_SIZE,
            bg="#1b1e29",
            highlightthickness=2,
            highlightbackground="#2f3547",
            cursor="crosshair",
        )
        self.canvas.pack(side=tk.LEFT)
        self.canvas.bind("<Button-1>", self.on_canvas_click)

        # Right: Control Panel
        panel = tk.Frame(main_frame, bg="#181b24", width=270, padx=16, pady=16)
        panel.pack(side=tk.LEFT, fill=tk.Y, padx=(12, 0))
        panel.pack_propagate(False)

        tk.Label(
            panel,
            text="DROP CALCULATOR",
            font=("Segoe UI", 14, "bold"),
            fg="#00d2ff",
            bg="#181b24",
        ).pack(anchor="w")

        self.status_label = tk.Label(
            panel,
            text="Loading live map...",
            font=("Segoe UI", 9),
            fg="#9aa4b2",
            bg="#181b24",
            wraplength=235,
            justify="left",
        )
        self.status_label.pack(anchor="w", pady=(4, 14))

        # Instructions
        steps_frame = tk.LabelFrame(
            panel,
            text=" How to use ",
            font=("Segoe UI", 9, "bold"),
            fg="#e5e9f0",
            bg="#181b24",
            bd=1,
            relief="solid",
            padx=10,
            pady=8,
        )
        steps_frame.pack(fill=tk.X, pady=(0, 14))

        steps = [
            ("1. Click", "Bus Start (Green)", "#2ecc71"),
            ("2. Click", "Bus End (Yellow)", "#f1c40f"),
            ("3. Click", "Target Drop (Red)", "#e74c3c"),
        ]
        for step, desc, color in steps:
            row = tk.Frame(steps_frame, bg="#181b24")
            row.pack(fill=tk.X, pady=2)
            tk.Label(row, text="●", fg=color, bg="#181b24", font=("Segoe UI", 10)).pack(side=tk.LEFT)
            tk.Label(row, text=f" {step}: {desc}", fg="#d8dee9", bg="#181b24", font=("Segoe UI", 9)).pack(side=tk.LEFT)

        # Terrain / Deploy Distance Slider
        tk.Label(
            panel,
            text="Glider Deploy Distance (m):",
            font=("Segoe UI", 9, "bold"),
            fg="#e5e9f0",
            bg="#181b24",
        ).pack(anchor="w")

        self.deploy_val_label = tk.Label(
            panel,
            text="320 m (Flat Terrain)",
            font=("Segoe UI", 9),
            fg="#00d2ff",
            bg="#181b24",
        )
        self.deploy_val_label.pack(anchor="w", pady=(2, 4))

        slider = ttk.Scale(
            panel,
            from_=180,
            to=550,
            orient=tk.HORIZONTAL,
            variable=self.deploy_offset_m,
            command=self._on_slider_change,
        )
        slider.pack(fill=tk.X, pady=(0, 16))

        # Results Box
        res_frame = tk.LabelFrame(
            panel,
            text=" Calculation ",
            font=("Segoe UI", 9, "bold"),
            fg="#e5e9f0",
            bg="#181b24",
            bd=1,
            relief="solid",
            padx=10,
            pady=10,
        )
        res_frame.pack(fill=tk.X, pady=(0, 16))

        self.results_text = tk.Label(
            res_frame,
            text="Place all 3 points\non the map to calculate.",
            font=("Consolas", 9),
            fg="#a3be8c",
            bg="#181b24",
            justify="left",
            anchor="w",
        )
        self.results_text.pack(fill=tk.X)

        # Legend
        legend = tk.Frame(panel, bg="#181b24")
        legend.pack(fill=tk.X, pady=(0, 16))
        for label, color in [("Jump Point", "#00d2ff"), ("Deploy Glider", "#c678dd")]:
            row = tk.Frame(legend, bg="#181b24")
            row.pack(fill=tk.X, pady=1)
            tk.Label(row, text="◆", fg=color, bg="#181b24", font=("Segoe UI", 10)).pack(side=tk.LEFT)
            tk.Label(row, text=f" {label}", fg="#cbd5e1", bg="#181b24", font=("Segoe UI", 9)).pack(side=tk.LEFT)

        # Buttons
        tk.Button(
            panel,
            text="Reset Points",
            font=("Segoe UI", 10, "bold"),
            bg="#2e3440",
            fg="#eceff4",
            activebackground="#3b4252",
            activeforeground="#ffffff",
            relief="flat",
            pady=8,
            command=self.reset_points,
        ).pack(fill=tk.X, pady=(0, 8))

        tk.Button(
            panel,
            text="Reload Live Map",
            font=("Segoe UI", 9),
            bg="#1f2430",
            fg="#9aa4b2",
            activebackground="#2e3440",
            activeforeground="#ffffff",
            relief="flat",
            pady=6,
            command=self._load_map_async,
        ).pack(fill=tk.X)

    def _on_slider_change(self, _value):
        val = int(self.deploy_offset_m.get())
        if val < 260:
            terrain = "High / Mountain"
        elif val < 380:
            terrain = "Flat Terrain"
        else:
            terrain = "Low / Sea Level"
        self.deploy_val_label.config(text=f"{val} m ({terrain})")
        if len(self.points) == 3:
            self.redraw()

    def _load_map_async(self):
        self.status_label.config(text="Fetching current map from fortnite-api.com...")
        threading.Thread(target=self._fetch_map, daemon=True).start()

    def _fetch_map(self):
        try:
            resp = requests.get(MAP_API_URL, timeout=12)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            img = img.resize((CANVAS_SIZE, CANVAS_SIZE), Image.Resampling.LANCZOS)
            self.map_image_pil = img
            self.root.after(0, lambda: self._on_map_loaded("Live map loaded (fortnite-api.com)"))
        except Exception as e:
            # Fallback grid if offline
            img = Image.new("RGB", (CANVAS_SIZE, CANVAS_SIZE), "#1b2838")
            draw = ImageDraw.Draw(img)
            step = CANVAS_SIZE // 8
            for i in range(0, CANVAS_SIZE, step):
                draw.line([(i, 0), (i, CANVAS_SIZE)], fill="#2a3f5f", width=1)
                draw.line([(0, i), (CANVAS_SIZE, i)], fill="#2a3f5f", width=1)
            self.map_image_pil = img
            self.root.after(0, lambda: self._on_map_loaded(f"Offline fallback grid ({e})"))

    def _on_map_loaded(self, msg: str):
        self.status_label.config(text=msg)
        self.map_photo = ImageTk.PhotoImage(self.map_image_pil)
        self.redraw()

    def on_canvas_click(self, event):
        if len(self.points) >= 3:
            # Clicking after 3 points updates the target drop point quickly
            self.points[2] = (event.x, event.y)
        else:
            self.points.append((event.x, event.y))
        self.redraw()

    def reset_points(self):
        self.points.clear()
        self.results_text.config(text="Place all 3 points\non the map to calculate.")
        self.redraw()

    @staticmethod
    def _px_to_meters(px: float) -> float:
        return (px / CANVAS_SIZE) * MAP_SIZE_METERS

    @staticmethod
    def _meters_to_px(m: float) -> float:
        return (m / MAP_SIZE_METERS) * CANVAS_SIZE

    @staticmethod
    def _project_point_on_segment(p, a, b):
        """Returns closest point on line segment AB to point P."""
        ax, ay = a
        bx, by = b
        px, py = p
        dx, dy = bx - ax, by - ay
        len_sq = dx * dx + dy * dy
        if len_sq == 0:
            return a
        t = ((px - ax) * dx + (py - ay) * dy) / len_sq
        t = max(0.0, min(1.0, t))
        return (ax + t * dx, ay + t * dy)

    def _draw_point(self, x, y, color, radius=7, label="", text_color="#ffffff"):
        self.canvas.create_oval(
            x - radius, y - radius, x + radius, y + radius,
            fill=color, outline="#0d1117", width=2
        )
        if label:
            self.canvas.create_text(
                x, y - radius - 10,
                text=label, fill=text_color, font=("Segoe UI", 9, "bold")
            )

    def redraw(self):
        self.canvas.delete("all")
        if self.map_photo:
            self.canvas.create_image(0, 0, anchor=tk.NW, image=self.map_photo)

        # Draw Bus Line if start & end exist
        if len(self.points) >= 2:
            p0, p1 = self.points[0], self.points[1]
            self.canvas.create_line(
                p0[0], p0[1], p1[0], p1[1],
                fill="#f1c40f", width=3, dash=(8, 4), arrow=tk.LAST
            )

        # Calculate and draw Jump + Deploy points
        if len(self.points) == 3:
            bus_start, bus_end, target = self.points
            jump_pt = self._project_point_on_segment(target, bus_start, bus_end)

            jx, jy = jump_pt
            tx, ty = target
            vec_x, vec_y = tx - jx, ty - jy
            dist_px = math.hypot(vec_x, vec_y)
            dist_m = self._px_to_meters(dist_px)

            deploy_m = self.deploy_offset_m.get()
            deploy_px = self._meters_to_px(deploy_m)

            if dist_px > 0:
                ux, uy = vec_x / dist_px, vec_y / dist_px
                # If distance to target is shorter than deploy offset, deploy immediately after jumping
                actual_deploy_px = min(dist_px, deploy_px)
                deploy_pt = (tx - ux * actual_deploy_px, ty - uy * actual_deploy_px)
            else:
                deploy_pt = target

            dx, dy = deploy_pt
            freefall_m = self._px_to_meters(math.hypot(dx - jx, dy - jy))
            glide_m = self._px_to_meters(math.hypot(tx - dx, ty - dy))

            # Draw Freefall Line (Jump -> Deploy)
            self.canvas.create_line(jx, jy, dx, dy, fill="#00d2ff", width=3)
            # Draw Glide Line (Deploy -> Target)
            self.canvas.create_line(dx, dy, tx, ty, fill="#c678dd", width=3, dash=(6, 4))

            # Draw calculated markers
            self._draw_point(jx, jy, "#00d2ff", radius=8, label="JUMP", text_color="#00d2ff")
            self._draw_point(dx, dy, "#c678dd", radius=7, label="DEPLOY", text_color="#e5c07b")

            # Time estimates
            time_freefall = freefall_m / FREEFALL_SPEED_H if freefall_m > 0 else 0
            time_glide = glide_m / GLIDER_SPEED_H if glide_m > 0 else 0
            total_time = time_freefall + time_glide

            self.results_text.config(
                text=(
                    f"Total Dist : {dist_m:6.0f} m\n"
                    f"Freefall   : {freefall_m:6.0f} m\n"
                    f"Gliding    : {glide_m:6.0f} m\n"
                    f"------------------------\n"
                    f"Est. Flight: {total_time:5.1f} s"
                )
            )

        # Draw user points on top
        labels = [("BUS START", "#2ecc71"), ("BUS END", "#f1c40f"), ("TARGET", "#e74c3c")]
        for i, (x, y) in enumerate(self.points):
            lbl, col = labels[i]
            self._draw_point(x, y, col, radius=7, label=lbl, text_color=col)


if __name__ == "__main__":
    root = tk.Tk()
    app = FortniteDropCalc(root)
    root.mainloop()
    root.mainloop()
