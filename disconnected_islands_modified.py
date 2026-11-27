# -*- coding: utf-8 -*-
"""
/***************************************************************************
 DisconnectedIslandsModified
                                 A QGIS plugin
 Finds disconnected "islands" in a road network layer, so that a routing tool will work between all nodes. A tolerance field allows for imperfect topology.
                             -------------------
        begin                : 2026-11-02
        copyright            : (C) 2026 by Magnus Jespersgaard / OG Author Peter Smythe - AfriGIS
        email                : ffmaje@forsyningen.dk
        git sha              : $Format:%H$
 ***************************************************************************/

/***************************************************************************
 *                                                                         *
 *   This program is free software; you can redistribute it and/or modify  *
 *   it under the terms of the GNU General Public License as published by  *
 *   the Free Software Foundation; either version 2 of the License, or     *
 *   (at your option) any later version.                                   *
 *                                                                         *
 ***************************************************************************/
"""
from __future__ import absolute_import
from builtins import range
from builtins import object

# Use qgis.PyQt so the plugin works under both PyQt5 (QGIS 3) and PyQt6 (QGIS 4).
from qgis.PyQt.QtCore import QSettings, QTranslator, QCoreApplication, Qt
from qgis.PyQt.QtWidgets import QAction, QApplication, QProgressBar
from qgis.PyQt.QtGui import QIcon, QColor

# QVariant was dropped from PyQt6. QGIS 4 expects QMetaType.Type.* when
# creating fields. Fall back to QVariant for QGIS 3 / PyQt5.
try:
    from qgis.PyQt.QtCore import QMetaType
    _FIELD_TYPE_INT = QMetaType.Type.Int
except (ImportError, AttributeError):
    from qgis.PyQt.QtCore import QVariant
    _FIELD_TYPE_INT = QVariant.Int

# Import the code for the dialog
from .disconnected_islands_modified_dialog import DisconnectedIslandsModifiedDialog
import os.path


from qgis.core import (
    Qgis,
    QgsProject,
    QgsCoordinateTransform,
    QgsVectorDataProvider,
    QgsField,
    QgsSymbol,
    QgsRendererCategory,
    QgsCategorizedSymbolRenderer,
    QgsGeometry,
    QgsPointXY,
    QgsWkbTypes,
)
from secrets import randbelow


class DisconnectedIslandsModified(object):
    """QGIS Plugin Implementation."""

    def _alignLeftVCenter(self):
        """Return AlignLeft|AlignVCenter for Qt5 and Qt6."""
        try:
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        except AttributeError:
            return Qt.AlignLeft | Qt.AlignVCenter

    def __init__(self, iface):
        """Constructor.

        :param iface: An interface instance that will be passed to this class
            which provides the hook by which you can manipulate the QGIS
            application at run time.
        :type iface: QgsInterface
        """
        # Save reference to the QGIS interface
        self.iface = iface
        # initialize plugin directory
        self.plugin_dir = os.path.dirname(__file__)
        # initialize locale
        locale = QSettings().value('locale/userLocale')
        if locale:
            locale = locale[0:2]
        else:
            locale = ''
        locale_path = os.path.join(
            self.plugin_dir,
            'i18n',
            'DisconnectedIslandsModified_{}.qm'.format(locale))

        if os.path.exists(locale_path):
            self.translator = QTranslator()
            self.translator.load(locale_path)
            # qVersion() string compare against '4.3.3' was a relic from the
            # Qt 4 / Qt 5 transition. Qt is well past that now, so just install.
            QCoreApplication.installTranslator(self.translator)

        # Create the dialog (after translation) and keep reference
        self.dlg = DisconnectedIslandsModifiedDialog()

        # Declare instance attributes
        self.actions = []
        self.menu = self.tr(u'&Disconnected Islands Modified')
        # TODO: We are going to let the user set this up in a future iteration
        self.toolbar = self.iface.addToolBar(u'DisconnectedIslandsModified')
        self.toolbar.setObjectName(u'DisconnectedIslandsModified')

        self.checkNetworkXModule()

    def tr(self, message):
        """Get the translation for a string using Qt translation API.

        We implement this ourselves since we do not inherit QObject.

        :param message: String for translation.
        :type message: str, QString

        :returns: Translated version of message.
        :rtype: QString
        """
        # noinspection PyTypeChecker,PyArgumentList,PyCallByClass
        return QCoreApplication.translate('DisconnectedIslandsModified', message)


    def add_action(
        self,
        icon_path,
        text,
        callback,
        enabled_flag=True,
        add_to_menu=True,
        add_to_toolbar=True,
        status_tip=None,
        whats_this=None,
        parent=None):
        """Add a toolbar icon to the toolbar."""

        icon = QIcon(icon_path)
        action = QAction(icon, text, parent)
        action.triggered.connect(callback)
        action.setEnabled(enabled_flag)

        if status_tip is not None:
            action.setStatusTip(status_tip)

        if whats_this is not None:
            action.setWhatsThis(whats_this)

        if add_to_toolbar:
            self.toolbar.addAction(action)

        if add_to_menu:
            self.iface.addPluginToVectorMenu(
                self.menu,
                action)

        self.actions.append(action)

        return action

    def initGui(self):
        """Create the menu entries and toolbar icons inside the QGIS GUI."""

        # Load the icon directly from disk. The old Qt resource system
        # (resources.py compiled with pyrcc5) is not supported by PyQt6,
        # so we no longer rely on ':/plugins/DisconnectedIslands/icon.png'.
        icon_path = os.path.join(self.plugin_dir, 'icon.png')
        self.add_action(
            icon_path,
            text=self.tr(u'Check for Disconnected Islands Modified'),
            callback=self.run,
            parent=self.iface.mainWindow())


    def unload(self):
        """Removes the plugin menu item and icon from QGIS GUI."""
        for action in self.actions:
            self.iface.removePluginVectorMenu(
                self.tr(u'&Disconnected Islands Modified'),
                action)
            self.iface.removeToolBarIcon(action)
        # remove the toolbar
        del self.toolbar

    def getAttributeIndex(self, lineLayer):
        """Find the attribute index, adding a new Int column, if necessary"""
        attrName = self.dlg.attributeNameEditBox.currentText()
        if self.dlg.newAttributeNameEditBox.text() != "":
            lineLayer.addAttribute(QgsField(self.dlg.newAttributeNameEditBox.text(), _FIELD_TYPE_INT))
            attrName = self.dlg.newAttributeNameEditBox.text()
        # TODO: If attrName is longer than 10, something fails later.  Move validation to a signal that checks storageType in the UI.
        if len(attrName) > 10 and lineLayer.storageType() == 'ESRI Shapefile':
            self.iface.messageBar().pushMessage("Error", "For ESRI Shapefiles, the maximum length of any attribute name is 10. Please choose a shorter attribute name.", level=Qgis.Critical)
            return -3
        attrIdx = lineLayer.dataProvider().fieldNameIndex(attrName)
        if attrIdx == -1:  # attribute doesn't exist, so create it
            caps = lineLayer.dataProvider().capabilities()
            if caps & QgsVectorDataProvider.AddAttributes:
                # QgsField accepts either a QVariant.Type (Qt5) or a
                # QMetaType.Type (Qt6) depending on the QGIS build.
                lineLayer.dataProvider().addAttributes(
                    [QgsField(attrName, _FIELD_TYPE_INT)]
                )
                attrIdx = lineLayer.dataProvider().fieldNameIndex(attrName)
                lineLayer.updateFields()
                if attrIdx == -1:
                    self.iface.messageBar().pushMessage("Error", "Failed to create attribute!", level=Qgis.Critical)
                    return -1
            else:
                self.iface.messageBar().pushMessage("Error", "Failed to add attribute!", level=Qgis.Critical)
                return -1
        else:
            # Maybe delete? Script doesnt work if overwrite is not checked
            if not self.dlg.overwriteCheckBox.isChecked():
                self.iface.messageBar().pushMessage("Error", "Attribute already exists - please tick Overwrite to confirm!", level=Qgis.Critical)
                return -2
        return attrIdx

    def checkNetworkXModule(self):
        """check for NetworkX module (especially for Mac) and prompt for install if missing."""
        try:
            from importlib import import_module
            import_module("networkx")
        except ImportError:
            self.iface.messageBar().pushMessage(
                "Error in plugin disconnected-islands-modified",
                "NetworkX module is required and missing. Please install it manually, e.g. 'pip install networkx' in the QGIS Python environment, then restart QGIS.",
                level=Qgis.Critical,
            )
            return -1
        return 0

    def _networkNodeKey(self, point, tolerance):
        return (int(point.x() / tolerance), int(point.y() / tolerance))

    def _coordinateInsideNodeCell(self, value, node_index, tolerance):
        """Return the closest safe coordinate in a node's int()-quantized cell."""
        margin = max(tolerance * 1e-9, abs(value) * 1e-15)
        if node_index > 0:
            lower = node_index * tolerance
            upper = (node_index + 1) * tolerance
        elif node_index < 0:
            lower = (node_index - 1) * tolerance
            upper = node_index * tolerance
        else:
            lower = -tolerance
            upper = tolerance
        return min(max(value, lower + margin), upper - margin)

    def prepareLineDegrouping(self, lineLayer, pointLayer, tolerance):
        """Move cabinet line ends temporarily so the graph keeps them separate."""
        if pointLayer.geometryType() != QgsWkbTypes.PointGeometry:
            raise ValueError("The degrouping layer must contain point geometries.")

        self._degroupEndpointPointIds = {}
        tolerance = max(float(tolerance), 1e-6)
        coordinateTransform = None
        if pointLayer.crs() != lineLayer.crs():
            coordinateTransform = QgsCoordinateTransform(
                pointLayer.crs(),
                lineLayer.crs(),
                QgsProject.instance().transformContext(),
            )

        targetNodeKeys = set()
        pointFeatureIdsByKey = {}
        pointCoordinatesByKey = {}
        for pointFeature in pointLayer.getFeatures():
            pointGeometry = pointFeature.geometry()
            if pointGeometry.isEmpty():
                continue
            points = (
                pointGeometry.asMultiPoint()
                if pointGeometry.isMultipart()
                else [pointGeometry.asPoint()]
            )
            for point in points:
                if coordinateTransform is not None:
                    point = coordinateTransform.transform(point)
                nodeKey = self._networkNodeKey(point, tolerance)
                targetNodeKeys.add(nodeKey)
                pointFeatureIdsByKey.setdefault(nodeKey, []).append(
                    pointFeature.id()
                )
                pointCoordinatesByKey.setdefault(nodeKey, []).append(
                    (pointFeature.id(), QgsPointXY(point))
                )

        graphUsesAllVertices = self.dlg.allRadioButton.isChecked()
        occupiedNodeKeys = set()
        linesById = {}
        endpoints = []
        for feature in lineLayer.getFeatures():
            originalGeometry = QgsGeometry(feature.geometry())
            geometry = QgsGeometry(originalGeometry)
            QgsGeometry.convertToSingleType(geometry)
            line = geometry.asPolyline()
            if len(line) < 2:
                continue

            featureId = feature.id()
            linesById[featureId] = (originalGeometry, list(line))
            graphPoints = line if graphUsesAllVertices else (line[0], line[-1])
            occupiedNodeKeys.update(
                self._networkNodeKey(point, tolerance) for point in graphPoints
            )

            for endpointIndex in sorted(set((0, len(line) - 1))):
                endpoint = line[endpointIndex]
                nodeKey = self._networkNodeKey(endpoint, tolerance)
                if nodeKey in targetNodeKeys:
                    endpoints.append(
                        (featureId, endpointIndex, endpoint, nodeKey)
                    )
                    self._degroupEndpointPointIds[
                        (featureId, endpointIndex)
                    ] = list(pointFeatureIdsByKey.get(nodeKey, []))
                else:
                    nearbyPoints = []
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            if dx == 0 and dy == 0:
                                continue
                            nearbyKey = (nodeKey[0] + dx, nodeKey[1] + dy)
                            nearby = pointCoordinatesByKey.get(nearbyKey, [])
                            for pointFeatureId, point in nearby:
                                distance = endpoint.distance(point)
                                if distance <= tolerance:
                                    nearbyPoints.append(
                                        (distance, pointFeatureId, nearbyKey)
                                    )

                    if nearbyPoints:
                        nearestPoint = min(nearbyPoints)
                        endpoints.append(
                            (featureId, endpointIndex, endpoint, nodeKey)
                        )
                        self._degroupEndpointPointIds[
                            (featureId, endpointIndex)
                        ] = [nearestPoint[1]]

        if not endpoints:
            return {}

        maxOffset = tolerance * 2
        cellSearchRadius = int(maxOffset / tolerance) + 2
        endpointOptions = {}
        for featureId, endpointIndex, endpoint, sourceKey in endpoints:
            options = []
            for xIndex in range(
                sourceKey[0] - cellSearchRadius,
                sourceKey[0] + cellSearchRadius + 1,
            ):
                x = self._coordinateInsideNodeCell(
                    endpoint.x(), xIndex, tolerance
                )
                for yIndex in range(
                    sourceKey[1] - cellSearchRadius,
                    sourceKey[1] + cellSearchRadius + 1,
                ):
                    candidateKey = (xIndex, yIndex)
                    if candidateKey in occupiedNodeKeys:
                        continue
                    y = self._coordinateInsideNodeCell(
                        endpoint.y(), yIndex, tolerance
                    )
                    candidate = QgsPointXY(x, y)
                    if self._networkNodeKey(candidate, tolerance) != candidateKey:
                        continue
                    distance = endpoint.distance(candidate)
                    if distance <= maxOffset:
                        options.append((candidateKey, candidate, distance))
            options.sort(key=lambda option: (option[2], option[0]))
            endpointOptions[(featureId, endpointIndex)] = options

        assignedNodeKeys = {}
        assignedEndpoints = {}

        def assignEndpoint(endpointKey, visitedNodeKeys):
            for nodeKey, candidate, _ in endpointOptions[endpointKey]:
                if nodeKey in visitedNodeKeys:
                    continue
                visitedNodeKeys.add(nodeKey)
                previousEndpoint = assignedNodeKeys.get(nodeKey)
                if previousEndpoint is None or assignEndpoint(
                    previousEndpoint, visitedNodeKeys
                ):
                    assignedNodeKeys[nodeKey] = endpointKey
                    assignedEndpoints[endpointKey] = (nodeKey, candidate)
                    return True
            return False

        endpointOrder = sorted(
            endpointOptions,
            key=lambda key: (len(endpointOptions[key]), key[0], key[1]),
        )
        for endpointKey in endpointOrder:
            if not endpointOptions[endpointKey] or not assignEndpoint(
                endpointKey, set()
            ):
                raise ValueError(
                    "Could not assign a unique degrouping position within "
                    "2 tolerance units. Nearby graph-node cells are occupied."
                )

        updatedLines = {}
        originalGeometries = {}
        for endpointKey, (_, candidate) in assignedEndpoints.items():
            featureId, endpointIndex = endpointKey
            if featureId not in updatedLines:
                originalGeometry, line = linesById[featureId]
                originalGeometries[featureId] = QgsGeometry(originalGeometry)
                updatedLines[featureId] = line
            updatedLines[featureId][endpointIndex] = candidate

        lineLayer.beginEditCommand("Temporarily degroup line endpoints")
        try:
            for featureId in sorted(updatedLines):
                temporaryGeometry = QgsGeometry.fromPolylineXY(
                    updatedLines[featureId]
                )
                if not lineLayer.changeGeometry(featureId, temporaryGeometry):
                    raise RuntimeError(
                        "Could not temporarily move line feature {}.".format(
                            featureId
                        )
                    )
            lineLayer.endEditCommand()
        except Exception:
            lineLayer.destroyEditCommand()
            raise

        return originalGeometries

    def assignCabinetPairGroups(
        self, connectedComponents, terminalOccurrencesByNode, nx
    ):
        """Assign lines to cabinet-pair, shared, or unpaired groups.

        ``terminalOccurrencesByNode`` maps graph nodes to terminal occurrences
        in the form ``(cabinet IDs, feature ID, endpoint index)``. Keeping the
        feature and endpoint in each record matters: two lines touching the
        same cabinet are still separate terminal occurrences.

        Each connected component is simplified for bridge and biconnected
        block analysis, while its original MultiGraph edges are retained so
        parallel line features are not lost. A bridge divides the component
        into two sides. The terminals on those sides determine whether its
        line belongs to one cabinet pair, is shared by multiple routes, or
        has an unpaired end. Non-bridge edges are classified using the
        terminals in their biconnected block, which identifies regions with
        alternate routes. Bridge edges are classified separately because
        their blocks may contain only one edge.

        Descriptive group keys are converted to sorted integer IDs at the end,
        so numbering is repeatable for the same graph.
        """
        featureGroupTokens = {}
        featureComponentById = {}
        for componentIndex, component in enumerate(connectedComponents):
            # Collect terminal occurrences and line IDs for this component.
            featureIds = set()
            componentTerminals = set()
            for node in component.nodes():
                componentTerminals.update(
                    terminalOccurrencesByNode.get(node, set())
                )
            componentCabinets = {
                terminal[0] for terminal in componentTerminals
            }

            for _, _, _, edgeData in component.edges(keys=True, data=True):
                featureIds.add(edgeData["fid"])

            if not featureIds:
                continue
            for featureId in featureIds:
                featureComponentById[featureId] = componentIndex

            # Bridge algorithms use a simple graph. Keep all original edges
            # by node pair so parallel line features remain available and a
            # duplicated connection is not mistaken for a single bridge.
            simpleGraph = nx.Graph()
            simpleGraph.add_nodes_from(component.nodes())
            edgeRecordsByPair = {}
            for startNode, endNode, _, edgeData in component.edges(
                keys=True, data=True
            ):
                # frozenset makes the node pair independent of edge direction.
                edgePair = frozenset((startNode, endNode))
                edgeRecordsByPair.setdefault(edgePair, []).append(
                    (edgeData["fid"], startNode, endNode)
                )
                simpleGraph.add_edge(startNode, endNode)

            # A node pair is a true bridge only if one line feature connects
            # it; parallel features provide an alternate connection.
            bridgePairs = {
                frozenset((startNode, endNode))
                for startNode, endNode in nx.bridges(simpleGraph)
            }
            bridgePairs = {
                edgePair
                for edgePair in bridgePairs
                if len(edgeRecordsByPair.get(edgePair, ())) == 1
            }

            # Record each edge's biconnected block and the terminals found in
            # that block. Non-bridge blocks identify regions with alternate
            # routes; bridge edges are classified separately below.
            blockByPair = {}
            blockTerminals = {}
            for blockIndex, blockEdges in enumerate(
                nx.biconnected_component_edges(simpleGraph)
            ):
                blockNodes = set()
                for startNode, endNode in blockEdges:
                    edgePair = frozenset((startNode, endNode))
                    blockByPair[edgePair] = blockIndex
                    blockNodes.update((startNode, endNode))
                blockTerminals[blockIndex] = set().union(
                    *(
                        terminalOccurrencesByNode.get(node, set())
                        for node in blockNodes
                    )
                ) if blockNodes else set()

            # Root a spanning tree so terminal sets on both sides of each
            # bridge can be found in one traversal rather than repeated
            # searches through the component.
            root = next(iter(simpleGraph.nodes()))
            parent = {root: None}
            traversal = [root]
            for node in traversal:
                for neighbour in simpleGraph.neighbors(node):
                    if neighbour not in parent:
                        parent[neighbour] = node
                        traversal.append(neighbour)

            subtreeTerminals = {
                node: set(terminalOccurrencesByNode.get(node, set()))
                for node in traversal
            }
            for node in reversed(traversal[1:]):
                subtreeTerminals[parent[node]].update(subtreeTerminals[node])

            totalTerminals = set(componentTerminals)
            terminalPartitionByPair = {}
            # Removing a bridge separates its child subtree from the rest.
            # Exactly one terminal occurrence on each side makes an
            # unambiguous cabinet pair.
            for edgePair in bridgePairs:
                startNode, endNode = tuple(edgePair)
                if parent.get(startNode) == endNode:
                    oneSide = subtreeTerminals[startNode]
                elif parent.get(endNode) == startNode:
                    oneSide = subtreeTerminals[endNode]
                else:
                    continue
                otherSide = totalTerminals - oneSide
                # Store both sides in a stable order so equivalent cuts get
                # the same group key regardless of traversal direction.
                partition = tuple(
                    sorted(
                        (
                            tuple(sorted(oneSide)),
                            tuple(sorted(otherSide)),
                        )
                    )
                )
                if len(oneSide) == 1 and len(otherSide) == 1:
                    # The cut has one terminal occurrence on each side.
                    oneCabinet = next(iter(oneSide))[0]
                    otherCabinet = next(iter(otherSide))[0]
                    edgeGroupKey = (
                        "pair",
                        tuple(sorted((oneCabinet, otherCabinet))),
                    )
                elif not oneSide or not otherSide:
                    # A terminal-free side is not a cabinet-to-cabinet route.
                    edgeGroupKey = (
                        "unpaired",
                        componentIndex,
                        partition,
                    )
                else:
                    # Multiple occurrences on either side make this section
                    # shared/ambiguous rather than a unique cabinet pair.
                    edgeGroupKey = (
                        "shared",
                        componentIndex,
                        ("cut", partition),
                    )
                terminalPartitionByPair[edgePair] = edgeGroupKey

            # Assign every original line edge its bridge partition or the
            # terminal set of its biconnected block.
            for edgePair, edgeRecords in edgeRecordsByPair.items():
                if edgePair in terminalPartitionByPair:
                    edgeToken = terminalPartitionByPair[edgePair]
                else:
                    blockIndex = blockByPair.get(edgePair)
                    blockTerminalSet = blockTerminals.get(blockIndex, set())
                    if blockIndex is None and len(edgePair) == 1:
                        loopNode = next(iter(edgePair))
                        blockTerminalSet = terminalOccurrencesByNode.get(
                            loopNode, set()
                        )
                    blockCabinets = {
                        terminal[0] for terminal in blockTerminalSet
                    }
                    # In a component containing at most two cabinets, an
                    # internal block can be assigned to that pair. A block
                    # with one cabinet is a self-pair (for example a loop).
                    if len(componentCabinets) <= 2 and len(blockCabinets) in (
                        1,
                        2,
                    ):
                        pairTerminals = tuple(sorted(blockCabinets))
                        if len(pairTerminals) == 1:
                            pairTerminals = (pairTerminals[0], pairTerminals[0])
                        edgeToken = ("pair", pairTerminals)
                    elif not blockTerminalSet:
                        # The block contains no selected cabinet endpoint.
                        edgeToken = (
                            "unpaired",
                            componentIndex,
                            ("block", blockIndex),
                        )
                    else:
                        # A block spanning more than one possible pair is
                        # kept separate as a shared/ambiguous section.
                        edgeToken = (
                            "shared",
                            componentIndex,
                            (
                                "block",
                                blockIndex,
                                tuple(sorted(blockTerminalSet)),
                            ),
                        )
                # All parallel line features for this node pair receive the
                # same token; their individual IDs remain distinct.
                for featureId, _, _ in edgeRecords:
                    featureGroupTokens.setdefault(featureId, set()).add(
                        edgeToken
                    )

        # A feature may contribute multiple graph edges. Keep that feature
        # together in a shared group if its edges imply different groups.
        featureGroupKeys = {}
        for featureId, tokens in featureGroupTokens.items():
            if len(tokens) == 1:
                featureGroupKeys[featureId] = next(iter(tokens))
            else:
                featureGroupKeys[featureId] = (
                    "shared",
                    featureComponentById[featureId],
                    tuple(sorted(tokens, key=repr)),
                )

        # Convert the descriptive keys into compact integer attribute values.
        groupKeys = sorted(set(featureGroupKeys.values()), key=repr)
        groupIdByKey = {
            groupKey: groupId for groupId, groupKey in enumerate(groupKeys)
        }
        featureGroups = {
            featureId: groupIdByKey[groupKey]
            for featureId, groupKey in featureGroupKeys.items()
        }
        return featureGroups

    def restoreLineGeometries(self, lineLayer, originalGeometries):
        """Restore the exact saved geometries after graph analysis."""
        if not originalGeometries:
            return

        failures = []
        lineLayer.beginEditCommand("Restore original line geometries")
        try:
            for featureId, geometry in originalGeometries.items():
                if not lineLayer.changeGeometry(featureId, geometry):
                    failures.append(featureId)
        finally:
            lineLayer.endEditCommand()

        if failures:
            raise RuntimeError(
                "Could not restore original geometry for feature(s): {}.".format(
                    ", ".join(str(featureId) for featureId in failures)
                )
            )

    def manipulateLineGeometryToStopAtPoints(
        self, lineLayer, pointLayer, maxDistanceForChange
    ):
        """Snap nearby line ends to points before building the network graph."""
        points = []
        for pointFeature in pointLayer.getFeatures():
            pointGeometry = pointFeature.geometry()
            if pointGeometry.isEmpty():
                continue
            pointList = (
                pointGeometry.asMultiPoint()
                if pointGeometry.isMultipart()
                else [pointGeometry.asPoint()]
            )
            points.extend(
                QgsPointXY(point.x(), point.y()) for point in pointList
            )

        maxSquaredDistance = maxDistanceForChange ** 2
        lineLayer.beginEditCommand("Snap lines to nearby points")
        try:
            for lineFeature in lineLayer.getFeatures():
                lineGeometry = lineFeature.geometry()
                QgsGeometry.convertToSingleType(lineGeometry)
                line = lineGeometry.asPolyline()
                if not line:
                    continue

                for point in points:
                    squaredDistance, _, afterVertex, _ = (
                        lineGeometry.closestSegmentWithContext(point)
                    )
                    if squaredDistance > maxSquaredDistance:
                        continue

                    if line[0].distance(point) < line[-1].distance(point):
                        snappedLine = [point] + line[afterVertex:]
                    else:
                        snappedLine = line[:afterVertex] + [point]
                    newGeometry = QgsGeometry.fromPolylineXY(snappedLine)
                    if not lineLayer.changeGeometry(
                        lineFeature.id(), newGeometry
                    ):
                        raise RuntimeError(
                            "Could not snap line feature {} to a point.".format(
                                lineFeature.id()
                            )
                        )
                    break
        except Exception:
            lineLayer.destroyEditCommand()
            raise
        else:
            lineLayer.endEditCommand()

    def populateLayerComboBoxes(self):
        """Add the current map layers to the layer selectors."""
        layerNames = [
            layer.name() for layer in self.iface.mapCanvas().layers()
        ]
        for comboBox in (
            self.dlg.layerRoadComboBox,
            self.dlg.layerPointComboBox,
            self.dlg.layerDegroupPointComboBox,
        ):
            comboBox.clear()
            comboBox.addItems(layerNames)

    def getSelectedLayers(self):
        """Return the input layers selected in the dialog."""
        project = QgsProject.instance()
        try:
            lineLayer = project.mapLayersByName(
                self.dlg.layerRoadComboBox.currentText()
            )[0]
            pointLayer = project.mapLayersByName(
                self.dlg.layerPointComboBox.currentText()
            )[0]
            degroupPointLayer = None
            if self.dlg.degroupRadioButton.isChecked():
                degroupPointLayer = project.mapLayersByName(
                    self.dlg.layerDegroupPointComboBox.currentText()
                )[0]
        except IndexError:
            self.iface.messageBar().pushMessage(
                "Error",
                "Failed to load one of the selected layers.",
                level=Qgis.Critical,
            )
            return None
        return lineLayer, pointLayer, degroupPointLayer

    def validateSelectedLayers(
        self, lineLayer, pointLayer, degroupPointLayer
    ):
        """Check that the selected layers have the required geometry types."""
        if lineLayer.geometryType() != QgsWkbTypes.LineGeometry:
            self.iface.messageBar().pushMessage(
                "Error",
                "The selected road layer must contain line geometries.",
                level=Qgis.Critical,
            )
            return False
        if pointLayer.geometryType() != QgsWkbTypes.PointGeometry:
            self.iface.messageBar().pushMessage(
                "Error",
                "The snap layer must contain point geometries.",
                level=Qgis.Critical,
            )
            return False
        if (
            degroupPointLayer is not None
            and degroupPointLayer.geometryType() != QgsWkbTypes.PointGeometry
        ):
            self.iface.messageBar().pushMessage(
                "Error",
                "The degrouping layer must contain point geometries.",
                level=Qgis.Critical,
            )
            return False
        return True

    def createModifiedLayer(self, sourceLayer):
        """Create and start editing a copy of the selected line layer."""
        from qgis.PyQt.QtWidgets import QFileDialog
        from qgis.core import QgsVectorFileWriter, QgsVectorLayer

        outputPath, _ = QFileDialog.getSaveFileName(
            self.iface.mainWindow(),
            "Save modified copy",
            "LayerModified.gpkg",
            "GeoPackage (*.gpkg)",
        )
        if not outputPath:
            return None

        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        options.fileEncoding = "UTF-8"
        error, errorMessage, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(
            sourceLayer,
            outputPath,
            QgsProject.instance().transformContext(),
            options,
        )
        if error != QgsVectorFileWriter.NoError:
            self.iface.messageBar().pushMessage(
                "Error",
                "Could not copy layer: {}".format(errorMessage),
                level=Qgis.Critical,
            )
            return None

        outputLayer = QgsVectorLayer(
            outputPath, sourceLayer.name() + "_modified", "ogr"
        )
        if not outputLayer.isValid():
            self.iface.messageBar().pushMessage(
                "Error",
                "Could not open the modified layer.",
                level=Qgis.Critical,
            )
            return None

        QgsProject.instance().addMapLayer(outputLayer)
        if not outputLayer.startEditing():
            self.iface.messageBar().pushMessage(
                "Error",
                "Could not start editing the modified layer.",
                level=Qgis.Critical,
            )
            return None
        return outputLayer

    def buildNetworkGraph(
        self, lineLayer, attributeIndex, tolerance, progress, nx
    ):
        """Build the line graph and find its connected components."""
        graph = nx.MultiGraph()
        terminalOccurrencesByNode = {}
        lineLayer.beginEditCommand("Clear group values and build graph")
        try:
            for count, feature in enumerate(lineLayer.getFeatures(), 1):
                progress.setValue(count)
                if not lineLayer.changeAttributeValue(
                    feature.id(), attributeIndex, -1
                ):
                    raise RuntimeError(
                        "Could not clear the group value for line {}.".format(
                            feature.id()
                        )
                    )

                geometry = feature.geometry()
                QgsGeometry.convertToSingleType(geometry)
                line = geometry.asPolyline()
                if len(line) < 2:
                    continue

                if self.dlg.degroupRadioButton.isChecked():
                    for endpointIndex, endpoint in (
                        (0, line[0]),
                        (len(line) - 1, line[-1]),
                    ):
                        pointIds = self._degroupEndpointPointIds.get(
                            (feature.id(), endpointIndex), []
                        )
                        if pointIds:
                            node = self._networkNodeKey(endpoint, tolerance)
                            occurrence = (
                                tuple(sorted(set(pointIds))),
                                feature.id(),
                                endpointIndex,
                            )
                            terminalOccurrencesByNode.setdefault(
                                node, set()
                            ).add(occurrence)

                if self.dlg.startEndRadioButton.isChecked():
                    graph.add_edge(
                        self._networkNodeKey(line[0], tolerance),
                        self._networkNodeKey(line[-1], tolerance),
                        fid=feature.id(),
                    )
                elif self.dlg.allRadioButton.isChecked():
                    for index in range(len(line) - 1):
                        graph.add_edge(
                            self._networkNodeKey(line[index], tolerance),
                            self._networkNodeKey(line[index + 1], tolerance),
                            fid=feature.id(),
                        )

                if count % 100 == 0:
                    QApplication.processEvents()
        except Exception:
            lineLayer.destroyEditCommand()
            raise
        else:
            lineLayer.endEditCommand()

        components = [
            graph.subgraph(nodes)
            for nodes in nx.connected_components(graph)
        ]
        return components, terminalOccurrencesByNode

    def getFeatureComponentGroups(self, connectedComponents):
        """Map each line feature to its connected component."""
        featureGroups = {}
        for componentIndex, component in enumerate(connectedComponents):
            for _, _, edgeData in component.edges(data=True):
                featureGroups[edgeData["fid"]] = componentIndex
        return featureGroups

    def updateGroupValues(self, lineLayer, attributeIndex, featureGroups):
        """Write the calculated group number to each line feature."""
        lineLayer.beginEditCommand("Update group values")
        try:
            for featureId, group in featureGroups.items():
                if not lineLayer.changeAttributeValue(
                    featureId, attributeIndex, group
                ):
                    raise RuntimeError(
                        "Could not update the group value for line {}.".format(
                            featureId
                        )
                    )
        except Exception:
            lineLayer.destroyEditCommand()
            raise
        else:
            lineLayer.endEditCommand()

    def updateLayerStyling(self, lineLayer, groupFieldName, groups):
        """Style the output layer with a different color for each group."""
        lineLayer.beginEditCommand("Update layer styling")
        try:
            categories = []
            for index, group in enumerate(sorted(groups)):
                symbol = QgsSymbol.defaultSymbol(lineLayer.geometryType())
                symbol.setColor(
                    QColor(randbelow(256), randbelow(256), randbelow(256))
                )
                if index > 0:
                    symbol.setWidth(symbol.width() * 5)
                categories.append(
                    QgsRendererCategory(group, symbol, str(group))
                )

            renderer = QgsCategorizedSymbolRenderer(
                groupFieldName, categories
            )
            lineLayer.setRenderer(renderer)
            lineLayer.triggerRepaint()
        except Exception:
            lineLayer.destroyEditCommand()
            raise
        else:
            lineLayer.endEditCommand()

    def processLineLayer(
        self, pointLayer, degroupPointLayer, outputLayer, nx
    ):
        """Snap, group, and save the modified line layer."""
        attributeIndex = self.getAttributeIndex(outputLayer)
        if attributeIndex < 0:
            return attributeIndex
        groupFieldName = outputLayer.fields().at(attributeIndex).name()

        progressMessage = self.iface.messageBar().createMessage(
            "Creating network graph..."
        )
        progress = QProgressBar()
        progress.setMaximum(outputLayer.featureCount())
        progress.setAlignment(self._alignLeftVCenter())
        progressMessage.layout().addWidget(progress)
        self.iface.messageBar().pushWidget(progressMessage, Qgis.Info)

        tolerance = max(self.dlg.toleranceSpinBox.value(), 0.000001)
        originalGeometries = {}
        try:
            self.manipulateLineGeometryToStopAtPoints(
                outputLayer,
                pointLayer,
                self.dlg.minDistSpinBox.value(),
            )
            if degroupPointLayer is not None:
                originalGeometries = self.prepareLineDegrouping(
                    outputLayer, degroupPointLayer, tolerance
                )
                if not originalGeometries:
                    self.iface.messageBar().pushMessage(
                        "Degrouping",
                        "No line endpoints shared a graph node with the "
                        "selected degrouping points.",
                        level=Qgis.Warning,
                    )

            connectedComponents, terminalOccurrencesByNode = (
                self.buildNetworkGraph(
                    outputLayer,
                    attributeIndex,
                    tolerance,
                    progress,
                    nx,
                )
            )
            self.restoreLineGeometries(outputLayer, originalGeometries)
            originalGeometries = {}

            featureGroups = self.getFeatureComponentGroups(
                connectedComponents
            )
            if degroupPointLayer is not None:
                featureGroups = self.assignCabinetPairGroups(
                    connectedComponents,
                    terminalOccurrencesByNode,
                    nx,
                )

            self.updateGroupValues(
                outputLayer, attributeIndex, featureGroups
            )
            groups = set(featureGroups.values())
            if self.dlg.stylingCheckBox.isChecked():
                self.updateLayerStyling(
                    outputLayer, groupFieldName, groups
                )

            if not outputLayer.commitChanges():
                raise RuntimeError(
                    "Could not save changes to the modified layer."
                )

            if degroupPointLayer is not None:
                successMessage = (
                    "Assigned {} cabinet-pair/shared groups in layer {}"
                    .format(len(groups), outputLayer.name())
                )
            else:
                successMessage = (
                    "Found main network and {} disconnected islands "
                    "modified in layer {}."
                    .format(max(len(groups) - 1, 0), outputLayer.name())
                )
        finally:
            try:
                if originalGeometries:
                    self.restoreLineGeometries(
                        outputLayer, originalGeometries
                    )
            finally:
                self.iface.messageBar().clearWidgets()

        self.iface.messageBar().pushMessage(
            successMessage, level=Qgis.Success
        )
        return 0

    def run(self):
        """Run the plugin using the layers selected in the dialog."""
        self.populateLayerComboBoxes()
        self.dlg.show()
        if not self.dlg.exec():
            return

        if self.checkNetworkXModule() < 0:
            return -4
        import networkx as nx

        selectedLayers = self.getSelectedLayers()
        if selectedLayers is None:
            return -1
        lineLayer, pointLayer, degroupPointLayer = selectedLayers
        if not self.validateSelectedLayers(
            lineLayer, pointLayer, degroupPointLayer
        ):
            return -1

        outputLayer = self.createModifiedLayer(lineLayer)
        if outputLayer is None:
            return

        try:
            return self.processLineLayer(
                pointLayer,
                degroupPointLayer,
                outputLayer,
                nx,
            )
        except Exception as error:
            self.iface.messageBar().pushMessage(
                "Error",
                "Processing failed: {}".format(error),
                level=Qgis.Critical,
            )
            return -1