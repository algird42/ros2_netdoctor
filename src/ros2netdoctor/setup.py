from setuptools import setup

setup(
    name='ros2netdoctor',
    version='1.0.0',
    packages=['ros2netdoctor'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/ros2netdoctor']),
        ('share/ros2netdoctor', ['package.xml', 'CHANGELOG.rst']),
    ],
    install_requires=['setuptools', 'psutil'],
    tests_require=['pytest'],
    maintainer='algird42',
    maintainer_email='algird42@users.noreply.github.com',
    description='Local and peer network diagnostics for ROS 2.',
    license='Apache-2.0',
    entry_points={'ros2cli.command': ['netdoctor = ros2netdoctor.command:NetworkDoctor']},
)
