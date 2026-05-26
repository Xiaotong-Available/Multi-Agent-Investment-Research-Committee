"""
启动股票分析专家系统前端服务
"""
import subprocess
import sys
import os

def main():
    # 检查是否安装了flask和flask-cors
    try:
        import flask
        import flask_cors
    except ImportError:
        print("安装依赖...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "flask", "flask-cors", "requests"])
    
    # 启动Flask服务
    os.chdir(os.path.join(os.path.dirname(__file__), 'api'))
    subprocess.run([sys.executable, "app.py"])

if __name__ == "__main__":
    main()