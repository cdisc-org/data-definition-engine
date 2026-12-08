<?xml version="1.0" encoding="UTF-8"?>
<!--
SPDX-License-Identifier: MIT

Copyright (c) 2026 CDISC

This stylesheet is part of the CDISC Data Definition Engine (DDE):
https://github.com/cdisc-org/data-definition-engine

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
-->
<!--
  Based on the Phase 1 POC stylesheet odm_2-0_transform.xsl (cdisc360i-pocs). Changes from it:
  - Annotations and instructions read this generator's Alias contexts (SDTM, completionInstructions) as well
    as the retired Phase 1 ones.
  - Items render at every group level. The POC rendered ItemRefs only under a Concept, so items placed directly
    on a Form or Section (a CRF not built from Biomedical Concepts, such as the DataExchange-ODM examples) were
    dropped. Every group now renders its ItemRef and ItemGroupRef children together in @OrderNumber order
    (children without one first, then document order), and a group of any other Type, or none, renders like a
    Section. Ported from crfutils' odm_2-0_crf.xsl (its stylesheet_changes.md, item 4).
-->
<xsl:stylesheet
    xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
    xmlns:odm="http://www.cdisc.org/ns/odm/v2.0"
    version="2.0"
    exclude-result-prefixes="odm">
    <xsl:output method="html" encoding="UTF-8" version="5" indent="yes"/>

    <!-- Display DataType and Length (0/1)? -->
    <xsl:param name="displayDataTypeLength" select="0" />

    <!-- Display DataType and Length (0/1)? -->
    <xsl:param name="displayAnnotations" select="1" />

    <xsl:template match="/">
        <html lang="en">
            <head>
                <title><xsl:value-of select="//odm:ItemGroupDef[@Type='Form']/@Name"/></title>
                <style>
                    body { font-family: Arial, sans-serif; margin: 20px; background-color: #f5f5f5; }
                    .container { max-width: 1200px; margin: 0 auto; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
                    h1 { color: #2c3e50; border-bottom: 3px solid #3498db; padding-bottom: 10px; }
                    h2 { color: #34495e; margin: 0px; background: #ecf0f1; padding: 10px; border-left: 4px solid #3498db; }
                    h3 { color: #2980b9; margin: 0px; }
                    h4 { color: #2980b9; margin: 0px; }
                    .form { margin: 20px 0; padding: 15px; border: 1px solid #bdc3c7; border-radius: 5px; background: #fafafa; }
                    .form-section { margin: 20px 0; padding: 15px; border: 1px solid #bdc3c7; border-radius: 5px; background: #fafafa; }
                    .concept-group { margin: 15px 0; padding: 10px; border: 1px solid #d5dbdb; border-radius: 3px; background: white; }
                    table { width: 100%; border-collapse: collapse; margin: 10px 0; }
                    th, td { padding: 8px 12px; text-align: left; border: 1px solid #bdc3c7; }
                    th { background-color: #3498db; color: white; font-weight: bold; }
                    tr:nth-child(even) { background-color: #f8f9fa; }
                    .field-label { font-weight: bold; color: #2c3e50; min-width: 150px; }
                    .field-value { padding: 5px; }
                    input[type="text"], input[type="date"], input[type="number"], select {
                        width: 250px; padding: 5px; border: 1px solid #bdc3c7; border-radius: 3px;
                        font-size: 14px;
                    }
                    input:focus, select:focus { outline: none; border-color: #3498db; box-shadow: 0 0 5px rgba(52, 152, 219, 0.3); }
                    .coding-info { font-weight: bold; font-size: 13px; color: #00aa00; font-style: italic; margin-top: 5px; }
                    .prespecified { background-color: #e8f5e8; font-weight: bold; }
                    .mandatory { color: #e74c3c; }
                    .footnote {font-size: 8pt;}
                    .question { font-weight: bold; color: #2980b9; margin-bottom: 10px; }
                    .annotation {background-color: LightYellow; border: 1px solid #ccc; padding: 5px; }
                    .form-instruction {
                      vertical-align: top;
                      white-space: pre; /* CSS 2.0 */
                      white-space: pre-wrap; /* CSS 2.1 */
                      /* CSS 3.0 */
                      white-space: -pre-wrap; /* Opera 4-6 */
                      white-space: -o-pre-wrap; /* Opera 7 */
                      white-space: -moz-pre-wrap; /* Mozilla */
                      white-space: -hp-pre-wrap; /* HP Printers */
                      word-wrap: break-word; /* IE 5+ */
                    }
                </style>
            </head>
            <body>
                    <!--
                     <div class="container">
                    <h1>Study: <xsl:value-of select="//odm:Study/@StudyName"/></h1>
                    <p><strong>Protocol: </strong> <xsl:value-of select="//odm:Study/@ProtocolName"/></p>
                    <p><strong>Description: </strong> <xsl:value-of select="//odm:Study/odm:Description/odm:TranslatedText"/></p>
                    <p><strong>Metadata Version: </strong> <xsl:value-of select="//odm:MetaDataVersion/odm:Description/odm:TranslatedText"/></p>
                     </div>
                    -->
                    <form id="cdashForm" method="post">
                        <xsl:apply-templates select="//odm:ItemGroupDef[@Type='Form']"/>
                    </form>
            </body>
        </html>
    </xsl:template>

    <xsl:template match="odm:ItemGroupDef[@Type='Form']">
        <div class="container">
            <h2><xsl:value-of select="@Name"/></h2>
            <!-- <p><xsl:value-of select="odm:Description/odm:TranslatedText"/></p> -->
            <!-- the generator writes the form's domains as Context='SDTM'; formAnnotation is the retired name -->
            <xsl:if test="$displayAnnotations = 1">
              <xsl:if test="odm:Alias[@Context='SDTM' or @Context='formAnnotation']">
                  <div class='annotation'><xsl:value-of select="(odm:Alias[@Context='SDTM'], odm:Alias[@Context='formAnnotation'])[1]/@Name"/></div>
              </xsl:if>
            </xsl:if>

            <xsl:call-template name="group-children"/>
        </div>
    </xsl:template>

    <xsl:template match="odm:ItemGroupDef[@Type='Section']">

        <div class="form-section">

            <h3>
                <xsl:value-of select="@Name"/>
            </h3>
            <!-- <p><xsl:value-of select="odm:Description/odm:TranslatedText"/></p> -->

            <!-- the generator writes Context='SDTM' and 'completionInstructions'; the formSection* names are retired -->
            <xsl:if test="$displayAnnotations = 1">
            <xsl:if test="odm:Alias[@Context='SDTM' or @Context='formSectionAnnotation']">
                <div class='annotation'><xsl:value-of select="(odm:Alias[@Context='SDTM'], odm:Alias[@Context='formSectionAnnotation'])[1]/@Name"/></div>
            </xsl:if>
            </xsl:if>
            <xsl:if test="odm:Alias[@Context='completionInstructions' or @Context='formSectionCompletionInstruction']">
                <div class='form-instruction'><xsl:value-of select="(odm:Alias[@Context='completionInstructions'], odm:Alias[@Context='formSectionCompletionInstruction'])[1]/@Name"/></div>
            </xsl:if>

            <xsl:call-template name="group-children"/>
        </div>
    </xsl:template>

    <xsl:template match="odm:ItemGroupDef[@Type='Concept']">
        <div class="concept-group">
            <h4><xsl:value-of select="@Name"/></h4>
            <!-- <p><xsl:value-of select="odm:Description/odm:TranslatedText"/></p> -->

            <xsl:if test="$displayAnnotations = 1">
              <!-- the concept's fixed values: test code and name, hidden prefilled items -->
              <xsl:if test="odm:Alias[@Context='SDTM']">
                  <div class='annotation'><xsl:value-of select="odm:Alias[@Context='SDTM']/@Name"/></div>
              </xsl:if>
              <xsl:for-each select="odm:Coding">
                      <div class="coding-info">
                          <xsl:value-of select="@SystemName"/>: <xsl:value-of select="@Code"/> (<xsl:value-of select="@System"/>)
                      </div>
              </xsl:for-each>
            </xsl:if>

            <xsl:call-template name="group-children"/>
        </div>

    </xsl:template>

    <!-- a group of any other Type, or none (Dataset, say): rendered like a Section, so its items are not lost -->
    <xsl:template match="odm:ItemGroupDef">
        <div class="form-section">
            <h3><xsl:value-of select="@Name"/></h3>
            <xsl:if test="$displayAnnotations = 1">
                <xsl:if test="odm:Alias[@Context='SDTM']">
                    <div class='annotation'><xsl:value-of select="odm:Alias[@Context='SDTM'][1]/@Name"/></div>
                </xsl:if>
            </xsl:if>
            <xsl:if test="odm:Alias[@Context='completionInstructions']">
                <div class='form-instruction'><xsl:value-of select="odm:Alias[@Context='completionInstructions'][1]/@Name"/></div>
            </xsl:if>
            <xsl:call-template name="group-children"/>
        </div>
    </xsl:template>

    <!--
      the children of the context group, whatever its Type: ItemRef and ItemGroupRef together, in @OrderNumber
      order (children without one first, then document order: the sort is stable and NaN sorts first). Each run
      of adjacent ItemRefs becomes one table of item rows; each ItemGroupRef renders the group it references.
    -->
    <xsl:template name="group-children">
        <xsl:variable name="children" as="element()*">
            <xsl:perform-sort select="odm:ItemRef | odm:ItemGroupRef">
                <xsl:sort select="@OrderNumber" data-type="number"/>
            </xsl:perform-sort>
        </xsl:variable>
        <xsl:for-each-group select="$children" group-adjacent="exists(self::odm:ItemRef)">
            <xsl:choose>
                <xsl:when test="current-grouping-key()">
                    <table>
                        <!--
                        <thead>
                            <tr>
                                <th>Field</th>
                                <th>Value</th>
                                <xsl:if test="$displayAnnotations = 1">
                                  <th>Details</th>
                                </xsl:if>

                            </tr>
                        </thead>
                        -->
                        <tbody>
                            <xsl:for-each select="current-group()">
                                <xsl:call-template name="item-row"/>
                            </xsl:for-each>
                        </tbody>
                    </table>
                    <div class="footnote"><span class="mandatory">*</span><span> Mandatory field</span></div>
                </xsl:when>
                <xsl:otherwise>
                    <xsl:for-each select="current-group()">
                        <xsl:variable name="groupOID" select="@ItemGroupOID"/>
                        <xsl:apply-templates select="//odm:ItemGroupDef[@OID=$groupOID]"/>
                    </xsl:for-each>
                </xsl:otherwise>
            </xsl:choose>
        </xsl:for-each-group>
    </xsl:template>

    <!-- an item row: question, response control, annotations; the context is an ItemRef -->
    <xsl:template name="item-row">
        <xsl:variable name="itemOID" select="@ItemOID"/>
        <xsl:variable name="itemDef" select="//odm:ItemDef[@OID=$itemOID]"/>

        <tr>
            <td class="field-label">
                <xsl:if test="@Mandatory='Yes'">
                    <span class="mandatory">* </span>
                </xsl:if>
                <xsl:choose>
                    <xsl:when test="$itemDef/odm:Prompt">
                        <xsl:value-of select="$itemDef/odm:Prompt/odm:TranslatedText"/>
                    </xsl:when>
                    <xsl:when test="$itemDef/odm:Question">
                        <xsl:value-of select="$itemDef/odm:Question/odm:TranslatedText"/>
                    </xsl:when>
                    <xsl:otherwise>
                        <xsl:value-of select="$itemDef/@Name"/>
                    </xsl:otherwise>
                </xsl:choose>
            </td>
            <td class="field-value">
                <xsl:choose>
                    <!-- Pre-specified values (read-only) -->
                    <xsl:when test="@PreSpecifiedValue">
                        <input type="text" name="{$itemDef/@Name}" value="{@PreSpecifiedValue}"
                               class="prespecified" readonly="readonly"/>
                    </xsl:when>

                    <!-- Date fields -->
                    <xsl:when test="$itemDef/@DataType='date'">
                        <input type="date" name="{$itemDef/@Name}" />
                    </xsl:when>

                    <!-- Numeric fields (ORRES) -->
                    <xsl:when test="$itemDef/@DataType='integer'">
                        <input type="number" name="{$itemDef/@Name}"
                               />
                    </xsl:when>

                    <!-- Dropdown for coded values -->
                    <xsl:when test="$itemDef/odm:CodeListRef">
                        <xsl:variable name="codeListOID" select="$itemDef/odm:CodeListRef/@CodeListOID"/>
                        <xsl:variable name="codeList" select="//odm:CodeList[@OID=$codeListOID]"/>
                        <xsl:variable name="codeListitems" select="count($codeList/odm:CodeListItem)"/>
                        <xsl:if test="$codeListitems > 2">
                            <select id="{$itemDef/@Name}" name="{$itemDef/@Name}" title="Field Name: {$itemDef/@Name}">
                                <option value="" title="Field Name: {$itemDef/@Name}">-- Select --</option>
                                <xsl:for-each select="$codeList/odm:CodeListItem">
                                    <option value="{@CodedValue}">
                                        <xsl:choose>
                                            <xsl:when test="odm:Decode/odm:TranslatedText">
                                                <xsl:value-of select="odm:Decode/odm:TranslatedText"/>
                                            </xsl:when>
                                            <xsl:otherwise>
                                                <xsl:value-of select="@CodedValue"/>
                                            </xsl:otherwise>
                                        </xsl:choose>
                                    </option>
                                </xsl:for-each>
                            </select>
                        </xsl:if>
                        <xsl:if test="$codeListitems &lt; 3">
                                <xsl:for-each select="$codeList/odm:CodeListItem">
                                    <input type="radio" name="{$itemDef/@Name}" title="Field Name: {$itemDef/@Name}" value="{@CodedValue}">
                                        <xsl:choose>
                                            <xsl:when test="odm:Decode/odm:TranslatedText">
                                                <xsl:value-of select="odm:Decode/odm:TranslatedText"/>
                                            </xsl:when>
                                            <xsl:otherwise>
                                                <xsl:value-of select="@CodedValue"/>
                                            </xsl:otherwise>
                                        </xsl:choose>
                                    </input>
                                </xsl:for-each>
                        </xsl:if>
                    </xsl:when>

                    <!-- Default text input -->
                    <xsl:otherwise>
                        <input type="text" name="{$itemDef/@Name}"
                               maxlength="{$itemDef/@Length}"/>
                    </xsl:otherwise>
                </xsl:choose>
            </td>

            <xsl:if test="$displayAnnotations = 1">
              <td>
                  <xsl:if test="$displayDataTypeLength = 1">
                      <div>
                          <strong>Type:</strong> <xsl:value-of select="$itemDef/@DataType"/>
                          <xsl:if test="$itemDef/@Length">
                              (<xsl:value-of select="$itemDef/@Length"/>)
                          </xsl:if>
                      </div>
                  </xsl:if>


                  <xsl:if test="$itemDef/odm:Alias[@Context='SDTM']">
                      <div class='annotation'><xsl:value-of select="$itemDef/odm:Alias[@Context='SDTM']/@Name"/></div>
                  </xsl:if>

                  <xsl:if test="$itemDef/odm:CodeListRef">
                      <xsl:variable name="codeListOID" select="$itemDef/odm:CodeListRef/@CodeListOID"/>
                      <xsl:variable name="codeList" select="//odm:CodeList[@OID=$codeListOID]"/>
                      <div class="coding-info">
                          <strong>CodeList: </strong> <xsl:value-of select="$codeList/@Name"/>
                          <xsl:if test="$codeList/odm:Coding">
                              (<xsl:value-of select="$codeList/odm:Coding/@Code"/>)
                          </xsl:if>
                      </div>
                  </xsl:if>
              </td>
            </xsl:if>
        </tr>
    </xsl:template>

</xsl:stylesheet>
