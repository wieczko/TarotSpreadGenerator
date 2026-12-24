import random
import tkinter as tk
from tkinter import messagebox, filedialog
from collections import OrderedDict
from PIL import Image, ImageTk
import os
import threading
import json
from datetime import datetime, timezone # Import timezone
import logging # Import logging for better error reporting

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Conditionally import pyttsx3. Keep this silent at import time to avoid alarming warnings
# when the user intentionally runs without TTS enabled. We'll notify the user via the GUI
# only when they attempt to use TTS.
_pyttsx3_available = False
try:
    import pyttsx3
    _pyttsx3_available = True
except ImportError:
    # Log at DEBUG level so running the app without TTS doesn't spam warnings on startup.
    logging.debug("pyttsx3 module not found; TTS will be disabled until installed.")
    pyttsx3 = None  # Ensure pyttsx3 is None if import fails

from tarot_cards import TAROT_CARDS

# Constants for file extensions and Tkinter events
IMAGE_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.gif', '.bmp']
CONFIGURE_EVENT = "<Configure>"
FRAME_CANDIDATES = ['frame', 'frame04', 'frame03', 'frame02', 'frame01']


class TarotSpreadApp:
    """Main application class for Tarot Spread Generator"""

    def __init__(self, root):
        self.root = root
        self.root.title("Generator Rozkładów Tarota")
        self.root.geometry("1200x800")
        self.root.configure(bg='#2b2b2b')

        # Initialize all instance attributes
        self.cards_frame = None
        self.image_cache = {}
        self.photo_cache = OrderedDict()
        self.photo_cache_limit = 200
        self.card_images = {}
        self.frame_inner_scale = 0.92
        self.frame_inner_adjust = 0.75
        self.default_images_dir = None
        self.available_frame_paths = {}
        self.frame_pil = None
        self.frame_inner_bbox_rel = None
        self.tts_engine = None
        self._tts_thread = None
        self._tts_stop_event = threading.Event()
        # Track whether we've already informed the user that TTS is unavailable
        self._tts_unavailable_notified = False
        self.saved_spreads_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved_spreads.json')
        self.saved_spreads = self._load_saved_spreads()
        self.num_entry = None
        self.save_name_entry = None
        self.saved_choice_var = None
        self.saved_menu = None
        self.scrollable_frame = None
        self._canvas_window_id = None
        self._resize_after_id = None
        self.canvas = None
        self.cards_container = None
        self._last_per_card = None
        self.current_spread = []

        self.auto_load_images()
        self._init_tts_engine() # Call helper for TTS engine initialization
        self.create_widgets()

        # Automatically generate 3 cards on startup so UI is not empty
        try:
            self.root.after(100, self._auto_generate_cards)
        except Exception as e:
            logging.warning(f"Could not schedule auto-generation: {e}")

    def _init_tts_engine(self):
        """Initializes the TTS engine if pyttsx3 is available."""
        global _pyttsx3_available # Access global flag
        if _pyttsx3_available:
            try:
                self.tts_engine = pyttsx3.init()
                try:
                    rate = self.tts_engine.getProperty('rate')
                    self.tts_engine.setProperty('rate', max(120, rate - 20))
                except RuntimeError as e:
                    logging.warning(f"Could not set TTS engine property: {e}")
            except RuntimeError as e:
                logging.error(f"Could not initialize TTS engine: {e}")
                self.tts_engine = None
                _pyttsx3_available = False # Update flag if init fails

    @staticmethod
    def create_filename_mapping():
        """Create mapping from card names to actual filenames"""
        filename_map = {}

        possible_dirs = [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "cards"),
            "cards",
        ]

        default_dir = None
        for dir_path in possible_dirs:
            if os.path.exists(dir_path):
                default_dir = dir_path
                break

        if not default_dir:
            return filename_map, None

        # Helper for mapping major arcana
        def map_major_arcana():
            major_arcana_order = [
                "The Fool", "The Magician", "The High Priestess", "The Empress",
                "The Emperor", "The Hierophant", "The Lovers", "The Chariot",
                "Strength", "The Hermit", "Wheel of Fortune", "Justice",
                "The Hanged Man", "Death", "Temperance", "The Devil",
                "The Tower", "The Star", "The Moon", "The Sun", "Judgement", "The World"
            ]
            for i, card_name in enumerate(major_arcana_order):
                filename_map[card_name] = f"{i:02d}-{card_name.replace(' ', '')}.jpg"

        # Helper for mapping minor arcana
        def map_minor_arcana():
            suit_file_mapping = {
                "Cups": "Cups", "Pentacles": "Pentacles", "Swords": "Swords", "Wands": "Wands"
            }
            rank_map = {
                "Ace": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5,
                "Six": 6, "Seven": 7, "Eight": 8, "Nine": 9, "Ten": 10,
                "Page": 11, "Knight": 12, "Queen": 13, "King": 14
            }
            for card_name in TAROT_CARDS.keys():
                if "of" in card_name:
                    parts = card_name.split(" of ")
                    if len(parts) == 2:
                        rank, suit = parts
                        if rank in rank_map and suit in suit_file_mapping:
                            num = rank_map[rank]
                            filename_map[card_name] = f"{suit_file_mapping[suit]}{num:02d}.jpg"

        map_major_arcana()
        map_minor_arcana()
        return filename_map, default_dir

    def _load_card_image_from_path(self, card_name, image_path):
        """Helper to load a single card image and its reversed version."""
        try:
            pil_img = Image.open(image_path).convert('RGBA')
            self.image_cache[card_name] = pil_img
            self.image_cache[card_name + "_reversed"] = pil_img.transpose(Image.Transpose.ROTATE_180)
            return True
        except Exception as e:
            logging.error(f"Błąd ładowania obrazu {image_path}: {e}")
            return False

    @staticmethod # Mark as static method
    def _compute_frame_inner_bbox(frame_pil: Image.Image):
        """Detect transparent inner bbox of the frame image.
        Returns (l_rel, t_rel, r_rel, b_rel) in 0..1 coordinates or None if not found.
        """
        try:
            alpha = frame_pil.split()[-1]
            thresh = 10
            mask = alpha.point(lambda p: 255 if p < thresh else 0)
            bbox = mask.getbbox()
            if not bbox:
                return None
            fw, fh = frame_pil.size
            l, t, r, b = bbox
            return l / fw, t / fh, r / fw, b / fh # Removed redundant parentheses
        except Exception as e:
            logging.error(f"Error computing frame inner bbox: {e}")
            return None

    def _set_frame_properties(self, chosen_name):
        """Helper to set frame scale based on chosen frame name."""
        if chosen_name == 'frame04':
            self.frame_inner_scale = 0.84
        elif chosen_name == 'frame':
            self.frame_inner_scale = 0.92
        elif chosen_name == 'frame03':
            self.frame_inner_scale = 0.86
        elif chosen_name == 'frame02':
            self.frame_inner_scale = 0.88
        elif chosen_name == 'frame01':
            self.frame_inner_scale = 0.90

    def _load_and_set_frame(self, frame_path, chosen_name):
        """Helper to load a frame image and compute its inner bbox and set properties."""
        try:
            self.frame_pil = Image.open(frame_path).convert('RGBA')
            self.frame_inner_bbox_rel = self._compute_frame_inner_bbox(self.frame_pil)
            self._set_frame_properties(chosen_name)
            return True
        except Exception as e:
            logging.error(f"Błąd ładowania ramki {frame_path}: {e}")
            self.frame_pil = None
            self.frame_inner_bbox_rel = None
            return False

    def _discover_frames_in_directory(self, directory):
        """Helper to discover available frame files in a given directory."""
        available_frames = {}
        for base in FRAME_CANDIDATES:
            for ext in IMAGE_EXTENSIONS:
                p = os.path.join(directory, base + ext)
                if os.path.exists(p):
                    available_frames[base] = p
        return available_frames

    def auto_load_images(self):
        """Automatically load card images from default directory"""
        filename_map, default_dir = self.create_filename_mapping()

        self.default_images_dir = default_dir
        self.available_frame_paths = {}

        if not default_dir or not os.path.exists(default_dir):
            self.frame_pil = None
            return

        for card_name, filename in filename_map.items():
            image_path = os.path.join(default_dir, filename)
            if os.path.exists(image_path):
                self._load_card_image_from_path(card_name, image_path)

        self.available_frame_paths = self._discover_frames_in_directory(default_dir)

        chosen = None
        chosen_name = None
        for name in FRAME_CANDIDATES:
            if name in self.available_frame_paths:
                chosen = self.available_frame_paths[name]
                chosen_name = name
                break

        if chosen:
            self._load_and_set_frame(chosen, chosen_name)
        else:
            self.frame_pil = None

    def _composite_framed_card(self, pil_img, width, height, is_reversed_flag, frame, bbox_rel):
        """Helper to composite a card image with a frame."""
        try:
            if bbox_rel:
                l_rel, t_rel, r_rel, b_rel = bbox_rel
                inner_box_w = max(1, int((r_rel - l_rel) * width))
                inner_box_h = max(1, int((b_rel - t_rel) * height))
                adj = float(getattr(self, 'frame_inner_adjust', 1.0))
                inner_w = max(1, min(inner_box_w, int(inner_box_w * adj)))
                inner_h = max(1, min(inner_box_h, int(inner_box_h * adj)))
                orig_w, orig_h = pil_img.size
                scale = min(inner_w / orig_w, inner_h / orig_h)
                new_w = max(1, int(orig_w * scale))
                new_h = max(1, int(orig_h * scale))
                resized_card = pil_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                if is_reversed_flag:
                    resized_card = resized_card.transpose(Image.Transpose.ROTATE_180)

                base = Image.new('RGBA', (width, height), (0, 0, 0, 0))
                inner_center_x = int(((l_rel + r_rel) / 2.0) * width)
                inner_center_y = int(((t_rel + b_rel) / 2.0) * height)
                offset = (inner_center_x - new_w // 2, inner_center_y - new_h // 2)
                base.paste(resized_card, offset, mask=resized_card)

                frame_resized = frame.resize((width, height), Image.Resampling.LANCZOS)
                return Image.alpha_composite(base, frame_resized.convert('RGBA'))
            else:
                inner_scale = float(getattr(self, 'frame_inner_scale', 0.92))
                target_w = max(1, int(width * inner_scale))
                target_h = max(1, int(height * inner_scale))
                orig_w, orig_h = pil_img.size
                scale = min(target_w / orig_w, target_h / orig_h)
                new_w = max(1, int(orig_w * scale))
                new_h = max(1, int(orig_h * scale))
                resized_card = pil_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                if is_reversed_flag:
                    resized_card = resized_card.transpose(Image.Transpose.ROTATE_180)
                base = Image.new('RGBA', (width, height), (0, 0, 0, 0))
                offset = ((width - new_w) // 2, (height - new_h) // 2)
                base.paste(resized_card, offset, mask=resized_card)
                frame_resized = frame.resize((width, height), Image.Resampling.LANCZOS)
                return Image.alpha_composite(base, frame_resized.convert('RGBA'))
        except Exception as e:
            logging.error(f"Error compositing framed card: {e}")
            return None

    def get_resized_photo(self, card_name, width, height, is_reversed_flag=False):
        """Return a PhotoImage for card_name scaled to (width, height), caching the result briefly.
        If is_reversed_flag=True, use the reversed PIL image if available.
        """
        frame = self.frame_pil
        frame_flag = 'frame' if frame is not None else 'noframe'
        key = f"{card_name}_{width}x{height}_{'rev' if is_reversed_flag else 'norm'}_{frame_flag}"

        if key in self.photo_cache:
            self.photo_cache.move_to_end(key)
            return self.photo_cache[key]

        pil_img = self.image_cache.get(card_name)
        if pil_img is None:
            # If the real image isn't available, fall back to a lightweight placeholder
            # so the GUI still shows a visual card representation on macOS or other envs
            # where deck images are missing or PhotoImage creation fails.
            try:
                return self._make_placeholder_photo(card_name, width, height, is_reversed_flag)
            except Exception as e:
                logging.debug(f"Could not create placeholder photo for {card_name}: {e}")
                if card_name in self.card_images:
                    return self.card_images[card_name]
                return None

        try:
            composite_img = None
            if frame is not None:
                composite_img = self._composite_framed_card(pil_img, width, height, is_reversed_flag, frame, self.frame_inner_bbox_rel)

            if composite_img is None:
                resized = pil_img.resize((width, height), Image.Resampling.LANCZOS)
                if is_reversed_flag and frame is None:
                    resized = resized.transpose(Image.Transpose.ROTATE_180)
                photo = ImageTk.PhotoImage(resized)
            else:
                photo = ImageTk.PhotoImage(composite_img)

            self.photo_cache[key] = photo
            self.photo_cache.move_to_end(key)
            while len(self.photo_cache) > self.photo_cache_limit:
                self.photo_cache.popitem(last=False)
            return photo
        except Exception as e:
            logging.error(f"Error getting resized photo for {card_name}: {e}")
            return None

    def _make_placeholder_photo(self, card_name, width, height, is_reversed_flag=False):
         """Create a simple placeholder PhotoImage with the card name.
         This is used when real card artwork cannot be loaded or displayed.
         """
         try:
             from PIL import ImageDraw, ImageFont
             bg = (40, 40, 40) if not is_reversed_flag else (60, 20, 20)
             w = max(1, int(width))
             h = max(1, int(height))
             img = Image.new('RGBA', (w, h), bg + (255,))
             draw = ImageDraw.Draw(img)
             # Try to use a reasonable font; fall back to default
             try:
                 font = ImageFont.truetype('DejaVuSans.ttf', max(12, int(w // 12)))
             except Exception:
                 font = ImageFont.load_default()
             text = card_name
             # Simple wrapping
             lines = []
             words = text.split()
             cur = ''
             for word in words:
                 test = (cur + ' ' + word).strip()
                 # Use textbbox instead of deprecated textsize (Pillow 10.0.0+)
                 bbox = draw.textbbox((0, 0), test, font=font)
                 tw = bbox[2] - bbox[0]  # right - left = width
                 if tw > w - 10 and cur:
                     lines.append(cur)
                     cur = word
                 else:
                     cur = test
             if cur:
                 lines.append(cur)
             # Vertical centering
             try:
                 bbox = draw.textbbox((0, 0), lines[0] if lines else "A", font=font)
                 line_h = bbox[3] - bbox[1]  # bottom - top = height
             except Exception:
                 line_h = 12
             total_h = len(lines) * (line_h + 2)
             y = max(5, (h - total_h) // 2)
             for line in lines:
                 bbox = draw.textbbox((0, 0), line, font=font)
                 tw = bbox[2] - bbox[0]  # width
                 th = bbox[3] - bbox[1]  # height
                 draw.text(((w - tw) // 2, y), line, fill=(230, 230, 230), font=font)
                 y += th + 2
             photo = ImageTk.PhotoImage(img)
             return photo
         except Exception as e:
             logging.debug(f"Failed to create placeholder image: {e}")
             return None

    def create_widgets(self):
        """Create main UI widgets"""
        top_frame = tk.Frame(self.root, bg='#2b2b2b', height=80)
        top_frame.pack(fill=tk.X, padx=20, pady=20)
        top_frame.pack_propagate(False)

        label = tk.Label(top_frame, text="Liczba kart do wylosowania (1-10):",
                         font=('Arial', 14), bg='#2b2b2b', fg='white')
        label.pack(side=tk.LEFT, padx=10)

        self.num_entry = tk.Entry(top_frame, font=('Arial', 14), width=10)
        self.num_entry.pack(side=tk.LEFT, padx=10)
        self.num_entry.insert(0, "3")

        gen_button = tk.Button(top_frame, text="Wylosuj Karty",
                               font=('Arial', 12), bg='#5a5a5a', fg='white',
                               command=self.generate_cards,
                               padx=20, pady=10)
        gen_button.pack(side=tk.LEFT, padx=10)

        read_all_btn = tk.Button(top_frame, text="Odczytaj cały rozkład",
                                 font=('Arial', 11), bg='#4a7a4a', fg='white', command=lambda: self.speak_spread(self.current_spread))
        read_all_btn.pack(side=tk.LEFT, padx=(8,4))

        stop_btn = tk.Button(top_frame, text="Stop", font=('Arial', 11), bg='#7a4a4a', fg='white', command=self.stop_speaking)
        stop_btn.pack(side=tk.LEFT, padx=(4,10))

        self.save_name_entry = tk.Entry(top_frame, font=('Arial', 11), width=20)
        self.save_name_entry.insert(0, "Nazwa rozkładu")
        self.save_name_entry.pack(side=tk.LEFT, padx=(6,4))

        save_btn = tk.Button(top_frame, text="Zapisz rozkład", font=('Arial', 11), bg='#3b66a8', fg='white', command=self.save_current_spread_dialog)
        save_btn.pack(side=tk.LEFT, padx=(4,8))

        self.saved_choice_var = tk.StringVar()
        saved_opts = ['brak'] + list(self.saved_spreads.keys())
        if len(saved_opts) > 1:
            self.saved_choice_var.set(saved_opts[1])
        else:
            self.saved_choice_var.set('brak')
        self.saved_menu = tk.OptionMenu(top_frame, self.saved_choice_var, *saved_opts)
        self.saved_menu.config(bg='#4a4a4a', fg='white')
        self.saved_menu.pack(side=tk.LEFT, padx=(4,4))

        load_btn = tk.Button(top_frame, text="Wczytaj", font=('Arial', 11), bg='#4a7a4a', fg='white', command=self.load_selected_saved)
        load_btn.pack(side=tk.LEFT, padx=(4,4))

        del_btn = tk.Button(top_frame, text="Usuń", font=('Arial', 11), bg='#7a4a4a', fg='white', command=self.delete_selected_saved)
        del_btn.pack(side=tk.LEFT, padx=(4,10))

        self.canvas = tk.Canvas(self.root, bg='#1a1a1a', highlightthickness=0)
        scrollbar = tk.Scrollbar(self.root, orient=tk.VERTICAL, command=self.canvas.yview)
        self.scrollable_frame = tk.Frame(self.canvas, bg='#1a1a1a')

        self.scrollable_frame.grid_columnconfigure(0, weight=1)

        self.scrollable_frame.bind(
            CONFIGURE_EVENT,
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )

        self._canvas_window_id = self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="n")

        def _on_canvas_configure(event):
            try:
                self.canvas.itemconfig(self._canvas_window_id, width=event.width)
            except tk.TclError as e:
                logging.error(f"Error configuring canvas item: {e}")

        def _debounced_configure(event):
            _on_canvas_configure(event)
            if self._resize_after_id:
                try:
                    self.root.after_cancel(self._resize_after_id)
                except ValueError as e:
                    logging.warning(f"Error cancelling after job: {e}")
            self._resize_after_id = self.root.after(100, self.update_message_wraps)

        self.canvas.bind(CONFIGURE_EVENT, _debounced_configure)
        self.canvas.configure(yscrollcommand=scrollbar.set)

        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        def _on_mousewheel(event):
            try:
                self.canvas.yview_scroll(-1 * int(event.delta / 120), "units")
            except Exception as e:
                logging.error(f"Error during mousewheel scroll: {e}")

        def _on_enter(event):
            self.canvas.bind_all("<MouseWheel>", _on_mousewheel)

        def _on_leave(event):
            try:
                self.canvas.unbind_all("<MouseWheel>")
            except Exception as e:
                logging.error(f"Error unbinding mousewheel: {e}")

        self.canvas.bind("<Enter>", _on_enter)
        self.canvas.bind("<Leave>", _on_leave)

        self.root.bind(CONFIGURE_EVENT, lambda e: self.root.after(100, self.update_message_wraps))

    def load_card_images(self):
        """Ask the user for a directory and load card images from it."""
        folder = filedialog.askdirectory(title="Wybierz folder z obrazami kart")
        if not folder:
            return
        self.load_card_images_from_folder(folder)

    def load_card_images_from_folder(self, folder: str):
        """Load card images from the specified directory path.
        This method tries several filename strategies:
        - exact match of the card name + extension (e.g. "The Fool.jpg")
        - use the project's filename mapping (e.g. "00-TheFool.jpg") when available
        """
        if not os.path.isdir(folder):
            messagebox.showerror('Błąd', f'Folder nie istnieje: {folder}')
            return

        self.card_images = {}
        loaded_count = 0

        # Create a filename mapping to support decks that use indexed filenames
        filename_map, _ = self.create_filename_mapping()

        for card_name in TAROT_CARDS.keys():
            image_path = None

            # First try direct name matches (user may have files named like "The Fool.jpg")
            for ext in IMAGE_EXTENSIONS:
                potential_path = os.path.join(folder, f"{card_name}{ext}")
                if os.path.exists(potential_path):
                    image_path = potential_path
                    break

            # Fallback: try the project's filename mapping (e.g. "00-TheFool.jpg")
            if not image_path and card_name in filename_map:
                mapped = filename_map[card_name]
                potential_path = os.path.join(folder, mapped)
                if os.path.exists(potential_path):
                    image_path = potential_path

            # Final fallback: try lowercase/underscore variants
            if not image_path:
                for ext in IMAGE_EXTENSIONS:
                    alt = card_name.replace(' ', '_')
                    potential_path = os.path.join(folder, f"{alt}{ext}")
                    if os.path.exists(potential_path):
                        image_path = potential_path
                        break

            if image_path:
                if self._load_card_image_from_path(card_name, image_path):
                    loaded_count += 1

        self.available_frame_paths = self._discover_frames_in_directory(folder)

        chosen = None
        chosen_name = None
        for name in FRAME_CANDIDATES:
            if name in self.available_frame_paths:
                chosen = self.available_frame_paths[name]
                chosen_name = name
                break

        if chosen:
            self._load_and_set_frame(chosen, chosen_name)
        else:
            self.frame_pil = None

        messagebox.showinfo("Info", f"Załadowano {loaded_count} obrazów kart z {len(TAROT_CARDS)} dostępnych")

    # --- saved spreads persistence ---
    def _load_saved_spreads(self):
        try:
            if os.path.exists(self.saved_spreads_file):
                with open(self.saved_spreads_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) else {}
        except (IOError, json.JSONDecodeError) as e:
            logging.error(f"Error loading saved spreads: {e}")
        return {}

    def _write_saved_spreads(self):
        try:
            with open(self.saved_spreads_file, 'w', encoding='utf-8') as f:
                json.dump(self.saved_spreads, f, ensure_ascii=False, indent=2)
        except IOError as e:
            logging.error(f"Error writing saved spreads: {e}")

    def save_current_spread_dialog(self):
        name = (self.save_name_entry.get() or '').strip()
        if not name or name == 'Nazwa rozkładu':
            messagebox.showerror('Błąd', 'Podaj nazwę rozkładu')
            return
        if name in self.saved_spreads:
            if not messagebox.askyesno('Nadpisz', f'Rozkład "{name}" już istnieje. Nadpisać?'):
                return
        if not self.current_spread:
            messagebox.showerror('Błąd', 'Brak wygenerowanego rozkładu do zapisania')
            return
        self.save_current_spread(name)

    def save_current_spread(self, name: str):
        try:
            cards = []
            for card_name, card_info, is_rev in self.current_spread:
                cards.append({'card': card_name, 'reversed': bool(is_rev)})
            self.saved_spreads[name] = {'created': datetime.now(timezone.utc).isoformat(), 'cards': cards}
            self._write_saved_spreads()
            self.update_saved_menu()
            messagebox.showinfo('Zapisano', f'Rozkład "{name}" zapisano')
        except Exception as e:
            logging.error(f"Nie udało się zapisać rozkładu: {e}")
            messagebox.showerror('Błąd', f'Nie udało się zapisać rozkładu: {e}')

    def update_saved_menu(self):
        try:
            menu = self.saved_menu['menu']
            menu.delete(0, 'end')
            opts = ['brak'] + list(self.saved_spreads.keys())
            for opt in opts:
                menu.add_command(label=opt, command=lambda v=opt: self.saved_choice_var.set(v))
            if len(opts) > 1:
                self.saved_choice_var.set(opts[1])
            else:
                self.saved_choice_var.set('brak')
        except Exception as e:
            logging.error(f"Error updating saved menu: {e}")

    def load_selected_saved(self):
        name = self.saved_choice_var.get()
        if not name or name == 'brak':
            messagebox.showerror('Błąd', 'Brak wybranego rozkładu')
            return
        self.load_saved_spread(name)

    def load_saved_spread(self, name: str):
        try:
            data = self.saved_spreads.get(name)
            if not data:
                messagebox.showerror('Błąd', f'Brak rozkładu "{name}"')
                return
            cards = data.get('cards', [])

            for widget in self.scrollable_frame.winfo_children():
                widget.destroy()
            self.current_spread = []
            cards_container = tk.Frame(self.scrollable_frame, bg='#1a1a1a')
            cards_container.grid(row=0, column=0, padx=20, pady=20, sticky='we')
            inner_frame = tk.Frame(cards_container, bg='#1a1a1a')
            inner_frame.pack(anchor='center')
            self.cards_container = inner_frame
            for i, entry in enumerate(cards):
                card_name = entry.get('card')
                is_rev = bool(entry.get('reversed', False))
                card_info = TAROT_CARDS.get(card_name) or {'name': card_name, 'meaning': '', 'reversed': ''}
                self.display_card_horizontal(inner_frame, card_name, card_info, i, is_rev)
                self.current_spread.append((card_name, card_info, is_rev))
            self.root.update_idletasks()
            self.update_message_wraps()
        except Exception as e:
            logging.error(f"Nie udało się wczytać rozkładu: {e}")
            messagebox.showerror('Błąd', f'Nie udało się wczytać rozkładu: {e}')

    def delete_selected_saved(self):
        name = self.saved_choice_var.get()
        if not name or name == 'brak':
            messagebox.showerror('Błąd', 'Brak wybranego rozkładu do usunięcia')
            return
        if not messagebox.askyesno('Usuń', f'Na pewno usunąć rozkład "{name}"?'):
            return
        try:
            if name in self.saved_spreads:
                del self.saved_spreads[name]
                self._write_saved_spreads()
                self.update_saved_menu()
                messagebox.showinfo('Usunięto', f'Rozkład "{name}" usunięto')
        except Exception as e:
            logging.error(f"Nie udało się usunąć rozkładu: {e}")
            messagebox.showerror('Błąd', f'Nie udało się usunąć rozkładu: {e}')

    # --- TTS methods ---
    def _tts_worker(self, text: str):
        try:
            if not self.tts_engine or not text:
                return
            self._tts_stop_event.clear()
            self.tts_engine.say(text)
            self.tts_engine.runAndWait()
        except RuntimeError as e:
            logging.error(f"Error in TTS worker: {e}")

    def speak_text(self, text: str):
        """Start speaking text in background (stops any previous speech)."""
        if not text:
            return
        if not self.tts_engine:
            # Only notify the user once via GUI to avoid repeated popups.
            if not getattr(self, '_tts_unavailable_notified', False):
                try:
                    messagebox.showinfo(
                        'Odtwarzanie mowy niedostępne',
                        'Moduł pyttsx3 nie jest zainstalowany dla tego interpretera Pythona.\n'
                        'Aby włączyć odczyt, zainstaluj pyttsx3 w używanym interpreterze,\n'
                        'np.: pip install pyttsx3\n\n'
                        'Najprościej: użyj wirtualnego środowiska dołączonego do projektu i uruchom:\n'
                        './venv_tarot/bin/python tarot_spread_generator_gui.py'
                    )
                except Exception as e:
                    logging.debug(f"Could not show TTS unavailable messagebox: {e}")
                self._tts_unavailable_notified = True
            return
        try:
            self.stop_speaking()
            t = threading.Thread(target=self._tts_worker, args=(text,), daemon=True)
            self._tts_thread = t
            t.start()
        except Exception as e:
            logging.error(f"Error starting TTS thread: {e}")

    def speak_card_meaning(self, card_info: dict, is_reversed_flag=False):
        if not card_info:
            return
        try:
            meaning = card_info.get('reversed') if (is_reversed_flag and 'reversed' in card_info) else card_info.get('meaning', '')
            name = card_info.get('name', '')
            text = f"{name}. {'Odwrócona.' if is_reversed_flag else ''} {meaning}"
            self.speak_text(text)
        except Exception as e:
            logging.error(f"Error speaking card meaning: {e}")

    def speak_spread(self, spread_list):
        if not spread_list:
            return
        try:
            parts = []
            for i, (card_name, card_info, is_rev) in enumerate(spread_list):
                name = card_info.get('name', card_name)
                meaning = card_info.get('reversed') if (is_rev and 'reversed' in card_info) else card_info.get('meaning', '')
                parts.append(f"Karta {i+1}: {name}. {'Odwrócona.' if is_rev else ''} {meaning}")
            full = ' . '.join(parts)
            self.speak_text(full)
        except Exception as e:
            logging.error(f"Error speaking spread: {e}")

    def stop_speaking(self):
        try:
            self._tts_stop_event.set()
            if self.tts_engine:
                self.tts_engine.stop()
        except RuntimeError as e:
            logging.error(f"Error stopping TTS engine: {e}")
        except Exception as e:
            logging.error(f"Error during stop speaking: {e}")

    def _auto_generate_cards(self):
        """Automatically generate 3 cards on startup for better UX"""
        try:
            # Just call generate_cards which already uses num_entry.get() which is "3"
            self.generate_cards()
        except Exception as e:
            logging.warning(f"Could not auto-generate cards on startup: {e}")

    def generate_cards(self):
        """Generate random tarot spread"""
        try:
            num_cards = int(self.num_entry.get())
            if not (1 <= num_cards <= 10):
                messagebox.showerror("Błąd", "Liczba musi być między 1 a 10.")
                return
        except ValueError:
            messagebox.showerror("Błąd", "Proszę podać prawidłową liczbę.")
            return

        for widget in self.scrollable_frame.winfo_children():
            widget.destroy()

        selected_cards = random.sample(list(TAROT_CARDS.items()), num_cards)

        self.current_spread = []

        cards_container = tk.Frame(self.scrollable_frame, bg='#1a1a1a')
        cards_container.grid(row=0, column=0, padx=20, pady=20, sticky='we')
        inner_frame = tk.Frame(cards_container, bg='#1a1a1a')
        inner_frame.pack(anchor='center')
        self.cards_container = inner_frame

        for i, (card_name, card_info) in enumerate(selected_cards):
            is_reversed = random.choice([True, False])
            self.display_card_horizontal(inner_frame, card_name, card_info, i, is_reversed)
            self.current_spread.append((card_name, card_info, is_reversed))

        self.root.update_idletasks()
        self.update_message_wraps()

    def display_card_horizontal(self, parent, card_name, card_info, index, is_reversed=False):
        """Display a single card in horizontal layout"""
        card_frame = tk.Frame(parent, bg='#2b2b2b',
                              relief=tk.RAISED, borderwidth=2)
        card_frame.pack(side=tk.LEFT, padx=15, pady=15)

        reversed_text = " (Odwrócona)" if is_reversed else ""
        header = tk.Label(card_frame,
                          text=f"Karta {index + 1}: {card_name}{reversed_text}",
                          font=('Arial', 12, 'bold'),
                          bg='#3b3b3b', fg='white')
        header.pack(fill=tk.X, padx=5, pady=3)

        pol_name = tk.Label(card_frame,
                            text=f"{card_info['name']}",
                            font=('Arial', 10, 'italic'),
                            bg='#2b2b2b', fg='lightblue')
        pol_name.pack(pady=2)

        img_label = None
        pil_key = card_name + ("_reversed" if is_reversed else "")
        if pil_key in self.image_cache:
            photo = self.get_resized_photo(card_name, 150, 250, is_reversed_flag=is_reversed)
            if photo:
                img_label = tk.Label(card_frame, image=photo, bg='#2b2b2b')
                img_label.image = photo
                setattr(img_label, '_is_card_image', True)
                setattr(img_label, '_card_name', card_name)
                setattr(img_label, '_is_reversed', is_reversed)
                setattr(img_label, '_last_img_size', (photo.width(), photo.height()))
                img_label.pack(padx=5, pady=5)
        else:
            if card_name in self.card_images:
                img_label = tk.Label(card_frame, image=self.card_images[card_name], bg='#2b2b2b')
                img_label.image = self.card_images[card_name]
                setattr(img_label, '_is_card_image', True)
                setattr(img_label, '_card_name', card_name)
                setattr(img_label, '_is_reversed', is_reversed)
                img_label.pack(padx=5, pady=5)

        meaning = card_info.get('reversed') if (is_reversed and 'reversed' in card_info) else card_info.get('meaning', '')
        msg_width = 170
        meaning_msg = tk.Message(card_frame, text=meaning, width=msg_width,
                                 font=('Arial', 10), bg='#1a1a1a', fg='white', justify=tk.LEFT)
        meaning_msg.pack(padx=5, pady=5)

        try:
            read_btn = tk.Button(card_frame, text="Odczytaj", font=('Arial', 10), bg='#4a7a4a', fg='white',
                                 command=lambda ci=card_info, rev=is_reversed: self.speak_card_meaning(ci, rev))
            read_btn.pack(pady=(0,6))
        except Exception as e:
            logging.error(f"Error creating read button: {e}")

        meaning_msg.config(bg='#1a1a1a')

        return card_frame

    def _get_card_image_target_size(self, per_card):
        """Helper to compute target size for card images."""
        img_target_w = max(80, int(per_card * 0.6))
        img_target_h = int(img_target_w * (250 / 150))
        img_target_w = min(350, img_target_w)
        img_target_h = min(600, img_target_h)
        return img_target_w, img_target_h

    def update_message_wraps(self):
        """Adjust Message widths to keep card texts readable and responsive."""
        if self.cards_container is None:
            return

        try:
            available_width = max(200, self.canvas.winfo_width() - 40)
            card_frames = [c for c in self.cards_container.winfo_children() if isinstance(c, tk.Frame)]
            n = max(1, len(card_frames))
            per_card = available_width / n
            new_width = int(min(400, max(120, per_card - 40)))

            if self._last_per_card is not None and abs(self._last_per_card - per_card) < 2:
                for card_frame in card_frames:
                    for w in card_frame.winfo_children():
                        if isinstance(w, tk.Message):
                            w.config(width=new_width)
                return

            self._last_per_card = per_card

            for card_frame in card_frames:
                for w in card_frame.winfo_children():
                    if isinstance(w, tk.Message):
                        w.config(width=new_width)
                    if isinstance(w, tk.Label) and getattr(w, '_is_card_image', False):
                        img_target_w, img_target_h = self._get_card_image_target_size(per_card)
                        last_size = getattr(w, '_last_img_size', None)
                        if last_size and last_size[0] == img_target_w and last_size[1] == img_target_h:
                            continue
                        photo = self.get_resized_photo(getattr(w, '_card_name', ''), img_target_w, img_target_h, is_reversed_flag=getattr(w, '_is_reversed', False))
                        if photo:
                            w.config(image=photo)
                            w.image = photo
                            setattr(w, '_last_img_size', (photo.width(), photo.height()))
        except Exception as e:
            logging.error(f"Error updating message wraps: {e}")

    def _reset_frame_attributes(self):
        """Helper to reset frame related attributes."""
        self.frame_pil = None
        self.frame_inner_bbox_rel = None

    def apply_frame_choice(self, choice):
        """Apply user's frame selection: 'auto', 'none', or name like 'frame02'.
        Clears photo cache so images are regenerated with/without frame and updates UI.
        """
        try:
            choice = (choice or '').strip()
            if choice == 'none':
                self._reset_frame_attributes()
            elif choice == 'auto' or not choice:
                chosen = None
                chosen_name = None
                for name in FRAME_CANDIDATES:
                    if self.available_frame_paths and name in self.available_frame_paths:
                        chosen = self.available_frame_paths[name]
                        chosen_name = name
                        break
                if chosen:
                    self._load_and_set_frame(chosen, chosen_name)
                else:
                    self._reset_frame_attributes()
            else:
                if self.available_frame_paths and choice in self.available_frame_paths:
                    path = self.available_frame_paths[choice]
                    self._load_and_set_frame(path, choice)
                else:
                    self._reset_frame_attributes()

            self.photo_cache.clear()
            self.update_message_wraps()
        except Exception as e:
            logging.error(f"Error applying frame choice: {e}")


def main():
    """Main entry point"""
    root = tk.Tk()
    root.title("Tarot Spread Generator - Generator Rozkładów Tarota")

    # Force a visible geometry and bring forward. This helps on macOS where windows
    # can start off-screen or behind other apps.
    try:
        root.geometry('1200x800+50+50')
        root.update_idletasks()  # Process geometry request
    except Exception:
        pass

    try:
        root.lift()
        root.attributes('-topmost', True)
    except Exception:
        pass

    # Create a small startup marker for debugging
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'last_startup.log'), 'w', encoding='utf-8') as f:
            f.write(f"Starting TarotSpreadApp at {datetime.now(timezone.utc).isoformat()}\n")
    except Exception:
        pass

    try:
        app = TarotSpreadApp(root)
    except Exception as e:
        # If initialization fails, write an error file and print to stdout so user can see it
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'startup_error.log'), 'w', encoding='utf-8') as f:
                import traceback
                f.write(f"Exception during TarotSpreadApp init: {e}\n")
                f.write(traceback.format_exc())
        except Exception:
            pass
        print(f"Error starting app: {e}")
        import traceback
        traceback.print_exc()
        raise

    # Remove the topmost attribute shortly after startup so the window behaves normally
    try:
        root.after(500, lambda: root.attributes('-topmost', False))
    except Exception:
        pass

    try:
        root.deiconify()
        root.focus_force()
        root.update()
    except Exception:
        pass

    # Final attempt to make window visible on macOS
    import platform
    if platform.system() == 'Darwin':
        try:
            root.after(100, root.lift)
            root.after(200, root.focus_set)
        except Exception:
            pass

    root.mainloop()


if __name__ == "__main__":
    main()
