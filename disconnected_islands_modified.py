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
    QgsRectangle,
    QgsSpatialIndex,
    QgsSymbol,
    QgsRendererCategory,
    QgsCategorizedSymbolRenderer,
    QgsGeometry,
    QgsFeature,
    QgsPointXY,
    QgsWkbTypes,
)
from secrets import randbelow


class DisconnectedIslandsModified(object):
    """QGIS Plugin Implementation."""

    def _alignLeftVCenter(self):
        """Return AlignLeft|AlignVCenter for Qt5 and Qt6."""
        return (
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignVCenter
        )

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
            self.iface.messageBar().pushMessage("Error", "For ESRI Shapefiles, the maximum length of any attribute name is 10. Please choose a shorter attribute name.", level=Qgis.MessageLevel.Critical)
            return -3
        attrIdx = lineLayer.dataProvider().fieldNameIndex(attrName)
        if attrIdx == -1:  # attribute doesn't exist, so create it
            caps = lineLayer.dataProvider().capabilities()
            if caps & QgsVectorDataProvider.Capability.AddAttributes:
                # QgsField accepts either a QVariant.Type (Qt5) or a
                # QMetaType.Type (Qt6) depending on the QGIS build.
                lineLayer.dataProvider().addAttributes(
                    [QgsField(attrName, _FIELD_TYPE_INT)]
                )
                attrIdx = lineLayer.dataProvider().fieldNameIndex(attrName)
                lineLayer.updateFields()
                if attrIdx == -1:
                    self.iface.messageBar().pushMessage("Error", "Failed to create attribute!", level=Qgis.MessageLevel.Critical)
                    return -1
            else:
                self.iface.messageBar().pushMessage("Error", "Failed to add attribute!", level=Qgis.MessageLevel.Critical)
                return -1
        else:
            # Maybe delete? Script doesnt work if overwrite is not checked
            if not self.dlg.overwriteCheckBox.isChecked():
                self.iface.messageBar().pushMessage("Error", "Attribute already exists - please tick Overwrite to confirm!", level=Qgis.MessageLevel.Critical)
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
                level=Qgis.MessageLevel.Critical,
            )
            return -1
        return 0

    def _networkNodeKey(self, point, tolerance):
        return (int(point.x() / tolerance), int(point.y() / tolerance))

    def prepareLineDegrouping(self, lineLayer, pointLayer, tolerance):
        """Find cabinet points that cut line features in the graph.

        A point can match either a line endpoint or a point along its interior.
        This method does not edit geometry; it records graph cut positions.
        Interior matches are later written as separate output line features.
        """
        if (
            pointLayer.geometryType()
            != QgsWkbTypes.GeometryType.PointGeometry
        ):
            raise ValueError("The degrouping layer must contain point geometries.")

        tolerance = max(float(tolerance), 1e-6)
        coordinateTransform = None
        if pointLayer.crs() != lineLayer.crs():
            coordinateTransform = QgsCoordinateTransform(
                pointLayer.crs(),
                lineLayer.crs(),
                QgsProject.instance().transformContext(),
            )

        cabinetPointsByIndexId = {}
        cabinetPointIndex = QgsSpatialIndex()
        spatialIndexId = 0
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
                point = QgsPointXY(point)
                indexFeature = QgsFeature()
                indexFeature.setId(spatialIndexId)
                indexFeature.setGeometry(QgsGeometry.fromPointXY(point))
                if not cabinetPointIndex.addFeature(indexFeature):
                    raise RuntimeError(
                        "Could not index degroup point feature {}.".format(
                            pointFeature.id()
                        )
                    )
                cabinetPointsByIndexId[spatialIndexId] = (
                    pointFeature.id(),
                    point,
                )
                spatialIndexId += 1

        cutsByFeature = {}
        mergeDistance = max(tolerance * 1e-6, 1e-9)
        for feature in lineLayer.getFeatures():
            geometry = QgsGeometry(feature.geometry())
            QgsGeometry.convertToSingleType(geometry)
            line = geometry.asPolyline()
            if len(line) < 2:
                continue

            cumulativeDistances = [0.0]
            for start, end in zip(line, line[1:]):
                cumulativeDistances.append(
                    cumulativeDistances[-1] + start.distance(end)
                )

            nearestMatchesByPointId = {}
            for segmentIndex, (start, end) in enumerate(zip(line, line[1:])):
                searchRectangle = QgsRectangle(
                    min(start.x(), end.x()) - tolerance,
                    min(start.y(), end.y()) - tolerance,
                    max(start.x(), end.x()) + tolerance,
                    max(start.y(), end.y()) + tolerance,
                )
                for pointIndexId in cabinetPointIndex.intersects(
                    searchRectangle
                ):
                    pointFeatureId, cabinetPoint = (
                        cabinetPointsByIndexId[pointIndexId]
                    )
                    dx = end.x() - start.x()
                    dy = end.y() - start.y()
                    segmentLengthSquared = dx * dx + dy * dy
                    if segmentLengthSquared == 0:
                        continue

                    fraction = (
                        (cabinetPoint.x() - start.x()) * dx
                        + (cabinetPoint.y() - start.y()) * dy
                    ) / segmentLengthSquared
                    fraction = min(max(fraction, 0.0), 1.0)
                    projectedPoint = QgsPointXY(
                        start.x() + fraction * dx,
                        start.y() + fraction * dy,
                    )
                    distance = cabinetPoint.distance(projectedPoint)
                    chainage = (
                        cumulativeDistances[segmentIndex]
                        + fraction * segmentLengthSquared ** 0.5
                    )
                    candidate = (
                        distance,
                        chainage,
                        projectedPoint,
                        pointFeatureId,
                    )
                    nearestMatch = nearestMatchesByPointId.get(pointIndexId)
                    if (
                        nearestMatch is None
                        or candidate[0] < nearestMatch[0]
                    ):
                        nearestMatchesByPointId[pointIndexId] = candidate

            featureCuts = []
            for pointIndexId, nearestMatch in nearestMatchesByPointId.items():
                distance, chainage, projectedPoint, pointFeatureId = (
                    nearestMatch
                )
                cabinetPoint = cabinetPointsByIndexId[pointIndexId][1]
                sameGraphNode = self._networkNodeKey(
                    cabinetPoint, tolerance
                ) == self._networkNodeKey(projectedPoint, tolerance)
                if distance > tolerance and not sameGraphNode:
                    continue

                featureCuts.append(
                    {
                        "chainage": chainage,
                        "point": projectedPoint,
                        "point_ids": [pointFeatureId],
                        "distance": distance,
                    }
                )

            featureCuts.sort(key=lambda cut: cut["chainage"])
            mergedCuts = []
            for cut in featureCuts:
                if (
                    mergedCuts
                    and abs(
                        mergedCuts[-1]["chainage"] - cut["chainage"]
                    ) <= mergeDistance
                ):
                    mergedCuts[-1]["point_ids"].extend(cut["point_ids"])
                    mergedCuts[-1]["distance"] = min(
                        mergedCuts[-1]["distance"], cut["distance"]
                    )
                else:
                    mergedCuts.append(cut)

            if mergedCuts:
                cutsByFeature[feature.id()] = mergedCuts

        return cutsByFeature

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

                    startDistance = line[0].distance(point)
                    endDistance = line[-1].distance(point)
                    snapStart = startDistance < endDistance
                    if snapStart:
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
                level=Qgis.MessageLevel.Critical,
            )
            return None
        return lineLayer, pointLayer, degroupPointLayer

    def validateSelectedLayers(
        self, lineLayer, pointLayer, degroupPointLayer
    ):
        """Check that the selected layers have the required geometry types."""
        if (
            lineLayer.geometryType()
            != QgsWkbTypes.GeometryType.LineGeometry
        ):
            self.iface.messageBar().pushMessage(
                "Error",
                "The selected road layer must contain line geometries.",
                level=Qgis.MessageLevel.Critical,
            )
            return False
        if (
            pointLayer.geometryType()
            != QgsWkbTypes.GeometryType.PointGeometry
        ):
            self.iface.messageBar().pushMessage(
                "Error",
                "The snap layer must contain point geometries.",
                level=Qgis.MessageLevel.Critical,
            )
            return False
        if (
            degroupPointLayer is not None
            and degroupPointLayer.geometryType()
            != QgsWkbTypes.GeometryType.PointGeometry
        ):
            self.iface.messageBar().pushMessage(
                "Error",
                "The degrouping layer must contain point geometries.",
                level=Qgis.MessageLevel.Critical,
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
        if error != QgsVectorFileWriter.WriterError.NoError:
            self.iface.messageBar().pushMessage(
                "Error",
                "Could not copy layer: {}".format(errorMessage),
                level=Qgis.MessageLevel.Critical,
            )
            return None

        outputLayer = QgsVectorLayer(
            outputPath, sourceLayer.name() + "_modified", "ogr"
        )
        if not outputLayer.isValid():
            self.iface.messageBar().pushMessage(
                "Error",
                "Could not open the modified layer.",
                level=Qgis.MessageLevel.Critical,
            )
            return None

        QgsProject.instance().addMapLayer(outputLayer)
        if not outputLayer.startEditing():
            self.iface.messageBar().pushMessage(
                "Error",
                "Could not start editing the modified layer.",
                level=Qgis.MessageLevel.Critical,
            )
            return None
        return outputLayer

    def buildNetworkGraph(
        self,
        lineLayer,
        attributeIndex,
        tolerance,
        progress,
        nx,
        degroupCutsByFeature,
    ):
        """Build the graph, cutting line paths at selected cabinet points.

        Point layers are not graph inputs. The snap layer may first change
        nearby line geometry. The degroup cuts create two distinct graph
        nodes at each matching cabinet location; output geometries are split
        later, after connected components and per-segment groups are known.
        """
        graph = nx.MultiGraph()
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

                featureId = feature.id()
                cumulativeDistances = [0.0]
                for start, end in zip(line, line[1:]):
                    cumulativeDistances.append(
                        cumulativeDistances[-1] + start.distance(end)
                    )

                markers = []
                vertexIndexes = (
                    range(len(line))
                    if self.dlg.allRadioButton.isChecked()
                    else (0, len(line) - 1)
                )
                for vertexIndex in vertexIndexes:
                    markers.append(
                        {
                            "chainage": cumulativeDistances[vertexIndex],
                            "point": line[vertexIndex],
                            "point_ids": [],
                        }
                    )
                for cut in degroupCutsByFeature.get(featureId, []):
                    markers.append(
                        {
                            "chainage": cut["chainage"],
                            "point": cut["point"],
                            "point_ids": cut["point_ids"],
                        }
                    )
                markers.sort(key=lambda marker: marker["chainage"])

                mergedMarkers = []
                markerMergeDistance = max(tolerance * 1e-6, 1e-9)
                for marker in markers:
                    if (
                        mergedMarkers
                        and abs(
                            mergedMarkers[-1]["chainage"]
                            - marker["chainage"]
                        )
                        <= markerMergeDistance
                    ):
                        mergedMarkers[-1]["point_ids"].extend(
                            marker["point_ids"]
                        )
                        if marker["point_ids"]:
                            mergedMarkers[-1]["point"] = marker["point"]
                    else:
                        mergedMarkers.append(marker)

                cutIndex = 0
                for marker in mergedMarkers:
                    if marker["point_ids"]:
                        marker["cut_index"] = cutIndex
                        cutIndex += 1
                    else:
                        marker["cut_index"] = None

                segmentIndex = 0
                for markerIndex in range(len(mergedMarkers) - 1):
                    startMarker = mergedMarkers[markerIndex]
                    endMarker = mergedMarkers[markerIndex + 1]
                    if (
                        endMarker["chainage"] - startMarker["chainage"]
                        <= markerMergeDistance
                    ):
                        continue

                    if startMarker["cut_index"] is None:
                        startNode = self._networkNodeKey(
                            startMarker["point"], tolerance
                        )
                    else:
                        startNode = (
                            "degroup",
                            featureId,
                            startMarker["cut_index"],
                            "after",
                        )

                    if endMarker["cut_index"] is None:
                        endNode = self._networkNodeKey(
                            endMarker["point"], tolerance
                        )
                    else:
                        endNode = (
                            "degroup",
                            featureId,
                            endMarker["cut_index"],
                            "before",
                        )

                    graph.add_edge(
                        startNode,
                        endNode,
                        fid=(featureId, segmentIndex),
                    )
                    if endMarker["cut_index"] is not None:
                        segmentIndex += 1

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
        return components

    def getFeatureComponentGroups(self, connectedComponents):
        """Map each (source feature, cabinet-delimited segment) to a group."""
        featureGroups = {}
        for componentIndex, component in enumerate(connectedComponents):
            for _, _, edgeData in component.edges(data=True):
                featureGroups[edgeData["fid"]] = componentIndex
        return featureGroups

    def _splitLineAtCabinetCuts(self, line, cuts, tolerance):
        """Return ordered line pieces between interior cabinet cut positions."""
        cumulativeDistances = [0.0]
        for start, end in zip(line, line[1:]):
            cumulativeDistances.append(
                cumulativeDistances[-1] + start.distance(end)
            )
        totalDistance = cumulativeDistances[-1]
        endpointMargin = max(tolerance * 1e-6, 1e-9)
        interiorCuts = [
            cut
            for cut in cuts
            if endpointMargin < cut["chainage"] < totalDistance - endpointMargin
        ]
        if not interiorCuts:
            return [QgsGeometry.fromPolylineXY(line)]

        boundaries = [
            {
                "chainage": 0.0,
                "point": line[0],
            }
        ]
        boundaries.extend(
            {
                "chainage": cut["chainage"],
                "point": cut["point"],
            }
            for cut in interiorCuts
        )
        boundaries.append(
            {
                "chainage": totalDistance,
                "point": line[-1],
            }
        )

        lineParts = []
        for startBoundary, endBoundary in zip(
            boundaries, boundaries[1:]
        ):
            startDistance = startBoundary["chainage"]
            endDistance = endBoundary["chainage"]
            part = [startBoundary["point"]]
            for vertexIndex in range(1, len(line) - 1):
                vertexDistance = cumulativeDistances[vertexIndex]
                if startDistance < vertexDistance < endDistance:
                    part.append(line[vertexIndex])
            part.append(endBoundary["point"])

            cleanedPart = []
            for point in part:
                if (
                    not cleanedPart
                    or cleanedPart[-1].distance(point) > 1e-12
                ):
                    cleanedPart.append(point)
            if len(cleanedPart) >= 2:
                lineParts.append(QgsGeometry.fromPolylineXY(cleanedPart))

        if len(lineParts) != len(interiorCuts) + 1:
            raise RuntimeError(
                "Could not split a line into all cabinet-delimited parts."
            )
        return lineParts

    def writeSegmentGroups(
        self, lineLayer, attributeIndex, segmentGroups, cutsByFeature, tolerance
    ):
        """Write group IDs and split output features at interior cabinets."""
        featureIdsBySource = {}
        for sourceFeatureId, segmentIndex in segmentGroups:
            featureIdsBySource.setdefault(sourceFeatureId, set()).add(
                segmentIndex
            )

        splitFeatures = []
        lineLayer.beginEditCommand("Write groups and split cabinet lines")
        try:
            for sourceFeatureId, segmentIndexes in featureIdsBySource.items():
                sourceFeature = lineLayer.getFeature(sourceFeatureId)
                if not sourceFeature.isValid():
                    raise RuntimeError(
                        "Could not reload source line {}.".format(
                            sourceFeatureId
                        )
                    )

                geometry = sourceFeature.geometry()
                QgsGeometry.convertToSingleType(geometry)
                line = geometry.asPolyline()
                if len(line) < 2:
                    continue

                cuts = cutsByFeature.get(sourceFeatureId, [])
                lineParts = self._splitLineAtCabinetCuts(
                    line, cuts, tolerance
                )
                if sorted(segmentIndexes) != list(range(len(lineParts))):
                    raise RuntimeError(
                        "The graph group mapping does not match the output "
                        "segments for line {}.".format(sourceFeatureId)
                    )

                sourceAttributes = sourceFeature.attributes()
                for segmentIndex, partGeometry in enumerate(lineParts):
                    group = segmentGroups[
                        (sourceFeatureId, segmentIndex)
                    ]
                    if segmentIndex == 0:
                        if len(lineParts) > 1 and not lineLayer.changeGeometry(
                            sourceFeatureId, partGeometry
                        ):
                            raise RuntimeError(
                                "Could not update source line {}.".format(
                                    sourceFeatureId
                                )
                            )
                        if not lineLayer.changeAttributeValue(
                            sourceFeatureId, attributeIndex, group
                        ):
                            raise RuntimeError(
                                "Could not assign a group to line {}.".format(
                                    sourceFeatureId
                                )
                            )
                    else:
                        splitFeature = QgsFeature(lineLayer.fields())
                        splitFeature.setAttributes(sourceAttributes)
                        splitFeature.setGeometry(partGeometry)
                        splitFeature.setAttribute(attributeIndex, group)
                        splitFeatures.append(splitFeature)

        except Exception:
            lineLayer.destroyEditCommand()
            raise
        else:
            lineLayer.endEditCommand()
        return splitFeatures

    def addSplitFeaturesToProvider(self, lineLayer, splitFeatures):
        """Insert split pieces with unique persistent GeoPackage feature IDs."""
        if not splitFeatures:
            return 0

        provider = lineLayer.dataProvider()
        nextFeatureId = max(
            0,
            max(
                (feature.id() for feature in lineLayer.getFeatures()),
                default=0,
            ),
        ) + 1
        primaryKeyIndexes = provider.pkAttributeIndexes()
        for offset, feature in enumerate(splitFeatures):
            featureId = nextFeatureId + offset
            feature.setId(featureId)
            for primaryKeyIndex in primaryKeyIndexes:
                feature.setAttribute(primaryKeyIndex, featureId)

        if not provider.addFeatures(splitFeatures):
            providerError = provider.lastError()
            message = "Could not save the split line features."
            if providerError:
                message = "{} {}".format(message, providerError)
            raise RuntimeError(message)

        lineLayer.updateExtents()
        lineLayer.triggerRepaint()
        return len(splitFeatures)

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
        """Snap, split at selected cabinets, group, and save the output copy."""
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
        self.iface.messageBar().pushWidget(
            progressMessage, Qgis.MessageLevel.Info
        )

        tolerance = max(self.dlg.toleranceSpinBox.value(), 0.000001)
        degroupCutsByFeature = {}
        try:
            self.manipulateLineGeometryToStopAtPoints(
                outputLayer,
                pointLayer,
                self.dlg.minDistSpinBox.value(),
            )
            if degroupPointLayer is not None:
                degroupCutsByFeature = self.prepareLineDegrouping(
                    outputLayer, degroupPointLayer, tolerance
                )
                if not degroupCutsByFeature:
                    self.iface.messageBar().pushMessage(
                        "Degrouping",
                        "No line features matched the selected degrouping "
                        "points within the graph tolerance.",
                        level=Qgis.MessageLevel.Warning,
                    )

            connectedComponents = self.buildNetworkGraph(
                outputLayer,
                attributeIndex,
                tolerance,
                progress,
                nx,
                degroupCutsByFeature,
            )

            segmentGroups = self.getFeatureComponentGroups(
                connectedComponents
            )

            splitFeatures = self.writeSegmentGroups(
                outputLayer,
                attributeIndex,
                segmentGroups,
                degroupCutsByFeature,
                tolerance,
            )
            groups = set(segmentGroups.values())
            if self.dlg.stylingCheckBox.isChecked():
                self.updateLayerStyling(
                    outputLayer, groupFieldName, groups
                )

            if not outputLayer.commitChanges():
                commitErrors = outputLayer.commitErrors()
                outputLayer.rollBack()
                errorMessage = "Could not save changes to the modified layer."
                if commitErrors:
                    errorMessage = "{} {}".format(
                        errorMessage, "; ".join(commitErrors)
                    )
                raise RuntimeError(
                    errorMessage
                )

            addedFeatureCount = self.addSplitFeaturesToProvider(
                outputLayer, splitFeatures
            )
            successMessage = (
                "Found {} connected groups in layer {} and added {} "
                "split line feature(s) at cabinet points."
                .format(
                    len(groups),
                    outputLayer.name(),
                    addedFeatureCount,
                )
            )
        finally:
            self.iface.messageBar().clearWidgets()

        self.iface.messageBar().pushMessage(
            successMessage, level=Qgis.MessageLevel.Success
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
                level=Qgis.MessageLevel.Critical,
            )
            return -1