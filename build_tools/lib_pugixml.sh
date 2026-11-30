#!/usr/bin/env bash

set -e

# CD into project directory
cd "$(dirname "$0")/../"

lockfile="/tmp/libs.lock"
exec 200>"$lockfile"
flock -x 200
if [ ! -d "libs" ]; then
    mkdir libs
fi
flock -u 200

TOOLS_PATH=$(pwd)/build_tools/tools
cd libs
LIB_PATH=$(pwd)

# Clean existing
install_dir=pugixml
exec 201>".build-pugixml.lock"
flock -x 201
if [[ -d "$install_dir" ]] && [ -t 0 ]; then
    read -r -p "This operation will overwrite an existing build of pugixml. Continue? [y/N] " res
    if [[ ! "${res,,}" =~ ^(yes|y)$ ]]; then
        echo "Aborting..."
        exit 0
    fi
fi

"$TOOLS_PATH/update_artifact" "pugixml" --invalidate
"$TOOLS_PATH/safe_rm" "$install_dir"

# Fetch version
version=$( cat ../build_tools/dependencies.txt | grep -Po "(?<=^PUGIXML=)(.*)$" )

# Clean existing
$TOOLS_PATH/safe_rm "pugixml-$version"
$TOOLS_PATH/safe_rm "pugixml-$version.tar.gz"

# ==== Download ====
wget -q --no-check-certificate "https://github.com/zeux/pugixml/releases/download/v$version/pugixml-$version.tar.gz"
tar -xzf "pugixml-$version.tar.gz"

# Move source
mkdir pugixml
mv "pugixml-$version/src/"* pugixml

# Update stored license
mv "pugixml-$version/LICENSE.md" ../licenses/PugiXML_LICENSE.txt

# ==== Clean Up ====
cd "$LIB_PATH"
rm -rf "pugixml-$version"
rm -f "pugixml-$version.tar.gz"

# Update artifacts.lock
$TOOLS_PATH/update_artifact "pugixml" "$version"

echo "✅ Successfully fetched PugiXML v$version source."