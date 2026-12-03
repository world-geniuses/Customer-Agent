import sys
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel
from PyQt6.QtGui import QFont, QIcon, QPixmap
from qfluentwidgets import FluentWindow,qrouter, NavigationItemPosition
from qfluentwidgets import FluentIcon as FIF
from qfluentwidgets import (
    BodyLabel,
    ImageLabel,
    MessageBoxBase,
    SubtitleLabel,
    TitleLabel,
)
from qfluentwidgets import Action
from utils.logger_loguru import get_logger
from utils.runtime_path import get_resource_path
from utils.version import __version__
import time

class Widget(QFrame):

    def __init__(self, text: str, parent=None):
        super().__init__(parent=parent)
        # 创建标题标签
        self.label = SubtitleLabel(text, self)
        # 创建水平布局
        self.hBoxLayout = QHBoxLayout(self)
        # 设置标签文本居中对齐
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # 将标签添加到布局中,设置居中对齐和拉伸因子1
        self.hBoxLayout.addWidget(self.label, 1, Qt.AlignmentFlag.AlignCenter)
        # 必须给子界面设置全局唯一的对象名
        self.setObjectName(text.replace(' ', '-'))

class AboutDialog(MessageBoxBase):
    """“关于我们”弹窗：展示较大的二维码和简短说明。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于我们")

        self.titleLabel = TitleLabel("关于我们", self)
        self.subtitleLabel = BodyLabel(
            f"Agent-Customer 电商 AI 客服 · v{__version__}", self
        )
        self.subtitleLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.qrLabel = ImageLabel(self)
        self.qrLabel.setImage(str(get_resource_path("icon/Customer-Agent-qr.png")))
        self.qrLabel.setFixedSize(360, 360)
        self.qrLabel.setScaledContents(True)

        self.captionLabel = BodyLabel("扫码加入 QQ 群，获取使用帮助与版本更新", self)
        self.captionLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.viewLayout.addWidget(
            self.titleLabel, 0, Qt.AlignmentFlag.AlignHCenter
        )
        self.viewLayout.addWidget(
            self.subtitleLabel, 0, Qt.AlignmentFlag.AlignHCenter
        )
        self.viewLayout.addSpacing(4)
        self.viewLayout.addWidget(
            self.qrLabel, 0, Qt.AlignmentFlag.AlignHCenter
        )
        self.viewLayout.addWidget(
            self.captionLabel, 0, Qt.AlignmentFlag.AlignHCenter
        )

        self.yesButton.setText("关闭")
        self.cancelButton.hide()
        self.widget.setFixedSize(480, 640)


class MainWindow(FluentWindow):
    def __init__(self):
        super().__init__()
        t = time.perf_counter()
        self.setWindowTitle('拼多多AI客服助手')
        self.setWindowIcon(QIcon(str(get_resource_path("icon/icon.ico"))))
        self.logger = get_logger("MainWindow")
        self.logger.info(f"  基础属性初始化: {time.perf_counter()-t:.2f}s")

        # 延迟加载的视图
        self.knowledge_view = None
        self.monitor_view = None
        self.keyword_manager_view = None
        self.user_manager_view = None
        self.log_view = None
        self.settingInterface = None

        t = time.perf_counter()
        # 立即初始化导航和窗口
        self.initWindow()
        self.logger.info(f"  initWindow: {time.perf_counter()-t:.2f}s")

        # 延迟加载各个视图，让窗口先显示
        QTimer.singleShot(200, self.lazy_load_views)

    def lazy_load_views(self):
        """延迟加载各个视图，提高启动速度"""
        t0 = time.perf_counter()
        # 局部按需导入，减少启动时的重依赖加载
        t = time.perf_counter()
        from ui.auto_reply_ui import AutoReplyUI
        self.logger.info(f"  import AutoReplyUI: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        from ui.keyword_ui import KeywordManagerWidget
        self.logger.info(f"  import KeywordManagerWidget: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        from ui.user_ui import UserManagerWidget
        self.logger.info(f"  import UserManagerWidget: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        from ui.log_ui import LogUI
        self.logger.info(f"  import LogUI: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        from ui.setting_ui import SettingUI
        self.logger.info(f"  import SettingUI: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        from ui.Knowledge_ui import KnowledgeUI
        self.logger.info(f"  import KnowledgeUI: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        self.monitor_view = AutoReplyUI(self)
        self.logger.info(f"  AutoReplyUI: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        self.keyword_manager_view = KeywordManagerWidget(self)
        self.logger.info(f"  KeywordManagerWidget: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        self.user_manager_view = UserManagerWidget(self)
        self.logger.info(f"  UserManagerWidget: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        self.log_view = LogUI(self)
        self.logger.info(f"  LogUI: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        self.knowledge_view = KnowledgeUI(self)
        self.logger.info(f"  KnowledgeUI: {time.perf_counter()-t:.2f}s")
        t = time.perf_counter()
        self.settingInterface = SettingUI(self)
        self.logger.info(f"  SettingUI: {time.perf_counter()-t:.2f}s")

        # 初始化导航
        self.initNavigation()
        self.logger.info(f"延迟视图初始化耗时: {time.perf_counter() - t0:.2f}s")

    # 初始化导航栏
    def initNavigation(self):
        self.navigationInterface.setExpandWidth(200)
        self.navigationInterface.setMinimumWidth(200)
        self.addSubInterface(self.monitor_view, FIF.CHAT, '自动回复')
        self.addSubInterface(self.keyword_manager_view, FIF.EDIT, '关键词管理')
        self.addSubInterface(self.user_manager_view, FIF.PEOPLE, '账号管理')
        self.addSubInterface(self.knowledge_view, FIF.DOCUMENT, '知识库')
        # 添加“关于我们”按钮
        self.navigationInterface.addItem(
            routeKey='contact_us',
            icon=FIF.QRCODE,
            text='关于我们',
            onClick=self.showAbout,
            selectable=False,
            position=NavigationItemPosition.BOTTOM
        )
        self.addSubInterface(self.log_view, FIF.HISTORY, '日志管理', NavigationItemPosition.BOTTOM)
        self.addSubInterface(self.settingInterface, FIF.SETTING, '设置', NavigationItemPosition.BOTTOM)


    # 初始化窗口
    def initWindow(self):
        # 先设置最小尺寸
        self.setMinimumWidth(1280)
        self.setMinimumHeight(720)
        
        # 设置默认尺寸（避免几何冲突）
        self.resize(1400, 800)
        
        # 最后最大化显示
        self.showMaximized()


    def showAbout(self):
        """显示“关于我们”弹窗"""
        try:
            AboutDialog(self).exec()
        except Exception as e:
            self.logger.error(f"显示关于我们失败: {e}")

    def closeEvent(self, a0):
        """ 重写窗口关闭事件，确保后台线程安全退出 """

        # 停止所有自动回复线程
        try:
            from ui.auto_reply_ui import auto_reply_manager
            auto_reply_manager.stop_all()
        except Exception:
            pass

        super().closeEvent(a0) 
