import os
import pygame
from PyQt6.QtWidgets import QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QFrame, QLabel, QPushButton, QFileDialog
from PyQt6.QtGui import QMovie, QPixmap
from PyQt6.QtCore import Qt

class PlayerWindow(QMainWindow):
    def init(self):
        super().init()
        self.setWindowTitle('My Aesthetic Player')
        self.resize(960, 560)
        pygame.mixer.init()
        self.is_paused = False
        self.movie = None
        self.load_styles()
        self.init_ui()

    def load_styles(self):
        style_path = os.path.join('ui', 'styles.qss')
        if os.path.exists(style_path):
            with open(style_path, 'r', encoding='utf-8') as f:
                self.setStyleSheet(f.read())

    def init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(24, 24, 24, 24)
        main_layout.setSpacing(20)
        left_col = QVBoxLayout()
        left_col.setSpacing(16)
        visual_card = QFrame()
        visual_card.setObjectName('Card')
        v_layout = QVBoxLayout(visual_card)
        v_layout.setContentsMargins(16, 16, 16, 16)
        header = QLabel('Сейчас играет')
        header.setObjectName('MutedText')
        v_layout.addWidget(header)
        self.visual_box = QLabel('Нажми Выбрать GIF/Обложку')
        self.visual_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.visual_box.setMinimumHeight(210)
        self.visual_box.setStyleSheet('background-color: rgba(0,0,0,80); border-radius: 14px;')
        v_layout.addWidget(self.visual_box)
        btn_gif = QPushButton('Выбрать GIF / Обложку')
        btn_gif.clicked.connect(self.choose_visual)
        v_layout.addWidget(btn_gif)
        left_col.addWidget(visual_card, stretch=3)
        control_card = QFrame()
        control_card.setObjectName('Card')
        c_layout = QVBoxLayout(control_card)
        c_layout.setContentsMargins(20, 18, 20, 18)
        self.track_label = QLabel('Трек не выбран')
        self.track_label.setObjectName('TrackTitle')
        c_layout.addWidget(self.track_label)
        sub_label = QLabel('Локальный режим')
        sub_label.setObjectName('MutedText')
        c_layout.addWidget(sub_label)
        btns_row = QHBoxLayout()
        btn_open = QPushButton('Открыть MP3')
        btn_open.clicked.connect(self.choose_track)
        self.btn_play = QPushButton('Пауза / Пуск')
        self.btn_play.clicked.connect(self.toggle_play)
        btns_row.addWidget(btn_open)
        btns_row.addWidget(self.btn_play)
        c_layout.addLayout(btns_row)
        left_col.addWidget(control_card, stretch=2)
        main_layout.addLayout(left_col, stretch=4)
        lyrics_card = QFrame()
        lyrics_card.setObjectName('Card')
        l_layout = QVBoxLayout(lyrics_card)
        l_layout.setContentsMargins(28, 28, 28, 28)
        l_layout.setSpacing(14)
        l_header = QLabel('Текст песни [LIVE]')
        l_header.setObjectName('MutedText')
        l_layout.addWidget(l_header)
        l_layout.addStretch()
        self.line_active = QLabel('И моя голова кругом,')
        self.line_active.setObjectName('ActiveLyric')
        self.line_active.setWordWrap(True)
        l_layout.addWidget(self.line_active)
        for text in ['когда мы с тобой сзади в Порше', 'Ты са-самая красивая,', 'са-самая красивая...']:
            lbl = QLabel(text)
            lbl.setObjectName('InactiveLyric')
            lbl.setWordWrap(True)
            l_layout.addWidget(lbl)
        l_layout.addStretch()
        main_layout.addWidget(lyrics_card, stretch=5)

    def choose_visual(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Выбери гифку', '', 'Images (*.gif *.png *.jpg .jpeg)')
        if not path:
            return
        if self.movie:
            self.movie.stop()
        if path.lower().endswith('.gif'):
            self.movie = QMovie(path)
            self.movie.setScaledSize(self.visual_box.size())
            self.visual_box.setMovie(self.movie)
            self.movie.start()
        else:
            pix = QPixmap(path).scaled(self.visual_box.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            self.visual_box.setPixmap(pix)

    def choose_track(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Выбери аудио', '', 'Audio (.mp3 *.wav *.ogg *.m4a)')
        if path:
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            self.is_paused = False
            self.track_label.setText(os.path.basename(path))

    def toggle_play(self):
        if self.is_paused:
            pygame.mixer.music.unpause()
            self.is_paused = False
        else:
            pygame.mixer.music.pause()
            self.is_paused = True
