import os
import sys
import csv
import io
from datetime import datetime
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, send_file
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from models import db, User, Message, Post, Reply, Survey, SurveyOption, Vote
from dotenv import load_dotenv

# 加载环境变量（本地开发用）
load_dotenv()

# 创建 Flask 应用
app = Flask(__name__)

# 配置密钥
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production-2024')

# 数据库配置
database_url = os.environ.get('DATABASE_URL')
if database_url:
    # 修复某些环境下的 postgres:// 前缀问题
    if database_url.startswith('postgres://'):
        database_url = database_url.replace('postgres://', 'postgresql://', 1)
    app.config['SQLALCHEMY_DATABASE_URI'] = database_url
else:
    # 本地开发使用 SQLite
    basedir = os.path.abspath(os.path.dirname(__file__))
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'class_platform.db')

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# 初始化数据库
db.init_app(app)

# 初始化登录管理
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login_page'
login_manager.login_message = '请先登录'

# 邀请码配置（可以随时修改）
INVITE_CODES = ['CLASS2025', 'STUDENT2025', 'TEACHER2025']


@login_manager.user_loader
def load_user(user_id):
    """加载用户"""
    return User.query.get(int(user_id))


# ==================== 页面路由 ====================

@app.route('/')
def index():
    """首页重定向"""
    if current_user.is_authenticated:
        return redirect(url_for('chat_page'))
    return redirect(url_for('login_page'))


@app.route('/login')
def login_page():
    """登录页面"""
    if current_user.is_authenticated:
        return redirect(url_for('chat_page'))
    return render_template('login.html')


@app.route('/chat')
@login_required
def chat_page():
    """聊天页面"""
    users = User.query.filter(User.id != current_user.id).all()
    return render_template('chat.html', users=users)


@app.route('/forum')
@login_required
def forum_page():
    """论坛页面"""
    posts = Post.query.order_by(Post.created_at.desc()).all()
    return render_template('forum.html', posts=posts)


@app.route('/forum/<int:post_id>')
@login_required
def post_detail(post_id):
    """帖子详情页面"""
    post = Post.query.get_or_404(post_id)
    replies = Reply.query.filter_by(post_id=post_id).order_by(Reply.created_at).all()
    return render_template('post_detail.html', post=post, replies=replies)


@app.route('/survey')
@login_required
def survey_page():
    """问卷列表页面"""
    surveys = Survey.query.order_by(Survey.created_at.desc()).all()
    return render_template('survey.html', surveys=surveys)


@app.route('/survey/create')
@login_required
def create_survey_page():
    """创建问卷页面"""
    return render_template('create_survey.html')


@app.route('/survey/<int:survey_id>')
@login_required
def survey_detail(survey_id):
    """问卷详情页面"""
    survey = Survey.query.get_or_404(survey_id)
    # 检查用户是否已投票
    user_voted = Vote.query.filter_by(
        survey_id=survey_id,
        user_id=current_user.id
    ).first() is not None
    return render_template('survey_detail.html', survey=survey, user_voted=user_voted)


# ==================== API 路由 - 用户认证 ====================

@app.route('/api/login', methods=['POST'])
def api_login():
    """用户登录"""
    try:
        data = request.get_json()
        username = data.get('username', '').strip()
        password = data.get('password', '')

        if not username or not password:
            return jsonify({'success': False, 'message': '请输入用户名和密码'})

        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            login_user(user)
            return jsonify({
                'success': True,
                'message': '登录成功',
                'user': user.to_dict()
            })
        else:
            return jsonify({'success': False, 'message': '用户名或密码错误'})

    except Exception as e:
        return jsonify({'success': False, 'message': f'登录失败: {str(e)}'})


@app.route('/api/register', methods=['POST'])
def api_register():
    """用户注册"""
    try:
        data = request.get_json()
        username = data.get('username', '').strip()
        password = data.get('password', '')
        nickname = data.get('nickname', '').strip()
        invite_code = data.get('invite_code', '').strip()

        # 验证输入
        if not all([username, password, nickname, invite_code]):
            return jsonify({'success': False, 'message': '请填写所有字段'})

        if len(username) < 3:
            return jsonify({'success': False, 'message': '用户名至少3个字符'})

        if len(password) < 6:
            return jsonify({'success': False, 'message': '密码至少6个字符'})

        # 验证邀请码
        if invite_code not in INVITE_CODES:
            return jsonify({'success': False, 'message': '邀请码无效'})

        # 检查用户名是否已存在
        if User.query.filter_by(username=username).first():
            return jsonify({'success': False, 'message': '用户名已存在'})

        # 创建用户
        user = User(username=username, nickname=nickname)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        # 自动登录
        login_user(user)

        return jsonify({
            'success': True,
            'message': '注册成功',
            'user': user.to_dict()
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'注册失败: {str(e)}'})


@app.route('/api/logout')
@login_required
def api_logout():
    """用户退出"""
    logout_user()
    return redirect(url_for('login_page'))


@app.route('/api/current_user')
@login_required
def get_current_user():
    """获取当前用户信息"""
    return jsonify({'success': True, 'user': current_user.to_dict()})


# ==================== API 路由 - 聊天功能 ====================

@app.route('/api/messages/<int:user_id>')
@login_required
def get_private_messages(user_id):
    """获取私聊消息"""
    try:
        messages = Message.query.filter(
            (
                    (Message.sender_id == current_user.id) &
                    (Message.receiver_id == user_id)
            ) | (
                    (Message.sender_id == user_id) &
                    (Message.receiver_id == current_user.id)
            )
        ).order_by(Message.created_at).limit(100).all()

        return jsonify([msg.to_dict() for msg in messages])

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/group_messages')
@login_required
def get_group_messages():
    """获取群聊消息"""
    try:
        messages = Message.query.filter_by(is_group=True).order_by(
            Message.created_at
        ).limit(100).all()

        return jsonify([msg.to_dict() for msg in messages])

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/send_message', methods=['POST'])
@login_required
def send_message():
    """发送消息"""
    try:
        data = request.get_json()
        content = data.get('content', '').strip()
        receiver_id = data.get('receiver_id')
        is_group = data.get('is_group', False)

        if not content:
            return jsonify({'success': False, 'message': '消息不能为空'})

        message = Message(
            sender_id=current_user.id,
            receiver_id=receiver_id if not is_group else None,
            content=content,
            is_group=is_group
        )
        db.session.add(message)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': message.to_dict()
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'发送失败: {str(e)}'})


@app.route('/api/poll_messages/<int:last_id>')
@login_required
def poll_messages(last_id):
    """轮询新消息（替代WebSocket）"""
    try:
        # 获取相关的新消息
        messages = Message.query.filter(
            Message.id > last_id,
            (
                    (Message.receiver_id == current_user.id) |
                    (Message.sender_id == current_user.id) |
                    (Message.is_group == True)
            )
        ).order_by(Message.id).limit(50).all()

        return jsonify([msg.to_dict() for msg in messages])

    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ==================== API 路由 - 论坛功能 ====================

@app.route('/api/posts', methods=['GET', 'POST'])
@login_required
def handle_posts():
    """处理帖子列表和创建"""
    if request.method == 'POST':
        try:
            data = request.get_json()
            title = data.get('title', '').strip()
            content = data.get('content', '').strip()

            if not title or not content:
                return jsonify({'success': False, 'message': '标题和内容不能为空'})

            post = Post(
                title=title,
                content=content,
                author_id=current_user.id
            )
            db.session.add(post)
            db.session.commit()

            return jsonify({
                'success': True,
                'message': '发布成功',
                'post': post.to_dict()
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'message': f'发布失败: {str(e)}'})

    else:
        # GET 请求
        posts = Post.query.order_by(Post.created_at.desc()).all()
        return jsonify([post.to_dict() for post in posts])


@app.route('/api/posts/<int:post_id>')
@login_required
def get_post(post_id):
    """获取单个帖子"""
    post = Post.query.get_or_404(post_id)
    return jsonify(post.to_dict())


@app.route('/api/posts/<int:post_id>/replies', methods=['GET', 'POST'])
@login_required
def handle_replies(post_id):
    """处理回复"""
    if request.method == 'POST':
        try:
            data = request.get_json()
            content = data.get('content', '').strip()

            if not content:
                return jsonify({'success': False, 'message': '回复内容不能为空'})

            reply = Reply(
                content=content,
                author_id=current_user.id,
                post_id=post_id
            )
            db.session.add(reply)
            db.session.commit()

            return jsonify({
                'success': True,
                'message': '回复成功',
                'reply': reply.to_dict()
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'message': f'回复失败: {str(e)}'})

    else:
        replies = Reply.query.filter_by(post_id=post_id).order_by(
            Reply.created_at
        ).all()
        return jsonify([reply.to_dict() for reply in replies])


# ==================== API 路由 - 问卷功能 ====================

@app.route('/api/surveys', methods=['GET', 'POST'])
@login_required
def handle_surveys():
    """处理问卷列表和创建"""
    if request.method == 'POST':
        try:
            data = request.get_json()
            title = data.get('title', '').strip()
            description = data.get('description', '').strip()
            options = data.get('options', [])

            if not title:
                return jsonify({'success': False, 'message': '问卷标题不能为空'})

            if len(options) < 2:
                return jsonify({'success': False, 'message': '至少需要2个选项'})

            # 创建问卷
            survey = Survey(
                title=title,
                description=description,
                creator_id=current_user.id
            )
            db.session.add(survey)
            db.session.flush()  # 获取 survey.id

            # 添加选项
            for option_text in options:
                if option_text.strip():
                    option = SurveyOption(
                        content=option_text.strip(),
                        survey_id=survey.id
                    )
                    db.session.add(option)

            db.session.commit()

            return jsonify({
                'success': True,
                'message': '问卷创建成功',
                'survey': survey.to_dict()
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'message': f'创建失败: {str(e)}'})

    else:
        surveys = Survey.query.order_by(Survey.created_at.desc()).all()
        return jsonify([s.to_dict() for s in surveys])


@app.route('/api/surveys/<int:survey_id>/vote', methods=['POST'])
@login_required
def vote_survey(survey_id):
    """投票"""
    try:
        data = request.get_json()
        option_id = data.get('option_id')

        if not option_id:
            return jsonify({'success': False, 'message': '请选择投票选项'})

        # 检查是否已投票
        existing_vote = Vote.query.filter_by(
            survey_id=survey_id,
            user_id=current_user.id
        ).first()

        if existing_vote:
            return jsonify({'success': False, 'message': '您已经投过票了'})

        # 创建投票
        vote = Vote(
            user_id=current_user.id,
            survey_id=survey_id,
            option_id=option_id
        )
        db.session.add(vote)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': '投票成功'
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'投票失败: {str(e)}'})


@app.route('/api/surveys/<int:survey_id>/export')
@login_required
def export_survey(survey_id):
    """导出问卷结果为CSV"""
    try:
        survey = Survey.query.get_or_404(survey_id)

        # 创建 CSV
        output = io.StringIO()
        writer = csv.writer(output)

        # 写入表头
        writer.writerow(['问卷标题', survey.title])
        writer.writerow(['创建者', survey.creator.nickname])
        writer.writerow(['创建时间', survey.created_at.strftime('%Y-%m-%d %H:%M')])
        writer.writerow([])  # 空行
        writer.writerow(['选项', '票数', '百分比', '投票者'])

        # 计算总票数
        total_votes = sum(opt.votes.count() for opt in survey.options)

        # 写入选项数据
        for option in survey.options:
            vote_count = option.votes.count()
            percentage = f"{(vote_count / total_votes * 100):.1f}%" if total_votes > 0 else "0%"
            voters = [vote.user.nickname for vote in option.votes]
            writer.writerow([
                option.content,
                vote_count,
                percentage,
                ', '.join(voters) if voters else '无'
            ])

        # 准备文件
        output.seek(0)
        bytes_output = io.BytesIO()
        bytes_output.write(output.getvalue().encode('utf-8-sig'))
        bytes_output.seek(0)

        return send_file(
            bytes_output,
            mimetype='text/csv',
            as_attachment=True,
            download_name=f'{survey.title}_调查结果.csv'
        )

    except Exception as e:
        return jsonify({'success': False, 'message': f'导出失败: {str(e)}'})


# ==================== 初始化数据库 ====================

def init_database():
    """初始化数据库和示例数据"""
    with app.app_context():
        # 创建所有表
        db.create_all()

        # 检查是否需要创建示例数据
        if not User.query.first():
            print("正在初始化数据库和示例数据...")

            # 创建管理员
            admin = User(
                username='admin',
                nickname='管理员',
                is_admin=True
            )
            admin.set_password('admin123')
            db.session.add(admin)

            # 创建示例用户
            users_data = [
                {'username': 'zhangsan', 'nickname': '张三'},
                {'username': 'lisi', 'nickname': '李四'},
                {'username': 'wangwu', 'nickname': '王五'},
                {'username': 'teacher', 'nickname': '班主任', 'is_admin': True}
            ]

            for user_data in users_data:
                user = User(
                    username=user_data['username'],
                    nickname=user_data['nickname'],
                    is_admin=user_data.get('is_admin', False)
                )
                user.set_password('123456')
                db.session.add(user)

            db.session.commit()

            # 创建示例群聊消息
            messages_data = [
                {'sender': 'teacher', 'content': '欢迎同学们加入班级交流平台！', 'is_group': True},
                {'sender': 'zhangsan', 'content': '大家好！', 'is_group': True},
                {'sender': 'lisi', 'content': '很高兴认识大家', 'is_group': True},
            ]

            for msg_data in messages_data:
                sender = User.query.filter_by(username=msg_data['sender']).first()
                if sender:
                    message = Message(
                        sender_id=sender.id,
                        content=msg_data['content'],
                        is_group=msg_data['is_group']
                    )
                    db.session.add(message)

            # 创建示例帖子
            post = Post(
                title='关于班级活动的建议',
                content='大家觉得这学期组织什么班级活动比较好？可以在这里讨论一下。',
                author_id=2  # zhangsan
            )
            db.session.add(post)
            db.session.flush()

            # 添加回复
            reply = Reply(
                content='我觉得可以组织一次春游！',
                author_id=3,  # lisi
                post_id=post.id
            )
            db.session.add(reply)

            # 创建示例问卷
            survey = Survey(
                title='班级春游地点选择',
                description='请大家投票选择最想去的地方',
                creator_id=5  # teacher
            )
            db.session.add(survey)
            db.session.flush()

            # 添加选项
            options_data = ['西湖', '灵隐寺', '宋城', '动物园']
            for option_text in options_data:
                option = SurveyOption(
                    content=option_text,
                    survey_id=survey.id
                )
                db.session.add(option)

            db.session.commit()
            print("数据库初始化完成！")
            print("\n预设账号：")
            print("管理员: admin / admin123")
            print("张三: zhangsan / 123456")
            print("李四: lisi / 123456")
            print("王五: wangwu / 123456")
            print("班主任: teacher / 123456")
            print("\n邀请码: CLASS2025, STUDENT2025, TEACHER2025")


# ==================== 应用启动 ====================

if __name__ == '__main__':
    # 初始化数据库
    init_database()

    # 启动应用
    print("\n班级交流平台启动中...")
    print("本地访问: http://localhost:5000")
    print("局域网访问: http://0.0.0.0:5000")
    app.run(debug=True, host='0.0.0.0', port=5000)