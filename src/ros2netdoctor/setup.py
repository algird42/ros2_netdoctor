from setuptools import setup

setup(
    name='ros2netdoctor',
    version='0.1.0',
    packages=['ros2netdoctor'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/ros2netdoctor']),
        ('share/ros2netdoctor', ['package.xml']),
    ],
    install_requires=['setuptools', 'psutil'],
    tests_require=['pytest'],
    maintainer='algird42',
    maintainer_email='algird42@users.noreply.github.com',
    description='Local environment checks for ROS 2 network diagnostics.',
    license='Apache-2.0',
    entry_points={'ros2cli.command': ['netdoctor = ros2netdoctor.command:NetworkDoctor']},
)
