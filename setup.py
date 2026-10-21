from setuptools import setup, find_packages

with open("pymumble_py3/constants.py", encoding="utf-8") as f:
  tp = f.readline()
  version_from_constant = "0"
  while tp:
      if "PYMUMBLE_VERSION" in tp:
        version_from_constant = tp.split('=')[1].strip().replace('"', '')
        break
      tp = f.readline()


with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

with open("requirements.txt", encoding="utf-8") as f:
    requirements = f.read().splitlines()

setup(
    name="pymumble-udp",
    version="0.0.1",
    author='hjdczy',
    author_email='hjdczy@foxmail.com',
    description="Mumble library used for multiple uses like making mumble bot.",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/JianyueLab-Org/pymumble_udp",
    license='GPLv3',
    packages=find_packages(),
    install_requires=requirements,
    include_package_data=True,
    classifiers=["Programming Language :: Python :: 3",
                 "License :: OSI Approved :: GNU General Public License v3 (GPLv3)",
                 "Operating System :: OS Independent",
                 ],
    python_requires='>=3.6',
    data_files=[('', ['LICENSE', 'requirements.txt', 'API.md'])],
)
