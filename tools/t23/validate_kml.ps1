# Development only (verify_T23 G1): validates KML files against the OGC KML 2.2 schema with .NET's XML Schema validator (Windows PowerShell 5.1
# or PowerShell 7). Reads local files only: the three schema files are given, nothing is resolved from the network.
#   -Schemas <folder with ogckml22.xsd, atom-author-link.xsd, xAL.xsd>   -List <file;file;...>
# Prints one line of JSON: {"validator": "...", "files": {"name.kml": ["line 3: ...", ...]}}
param([Parameter(Mandatory = $true)][string]$Schemas, [Parameter(Mandatory = $true)][string]$List)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

function New-Settings([bool]$dtd) {
    $s = New-Object System.Xml.XmlReaderSettings
    $s.XmlResolver = $null
    $s.DtdProcessing = if ($dtd) { [System.Xml.DtdProcessing]::Ignore } else { [System.Xml.DtdProcessing]::Prohibit }
    return $s
}

$set = New-Object System.Xml.Schema.XmlSchemaSet
$set.XmlResolver = $null
$known = [ordered]@{ 'urn:oasis:names:tc:ciq:xsdschema:xAL:2.0' = 'xAL.xsd'; 'http://www.w3.org/2005/Atom' = 'atom-author-link.xsd'; 'http://www.opengis.net/kml/2.2' = 'ogckml22.xsd' }
foreach ($ns in $known.Keys) {
    $r = [System.Xml.XmlReader]::Create((Join-Path $Schemas $known[$ns]), (New-Settings $true))
    try { [void]$set.Add($ns, $r) } finally { $r.Close() }
}
$set.Compile()
if ($set.Count -ne $known.Count -or -not $set.GlobalElements.Contains((New-Object System.Xml.XmlQualifiedName('kml', 'http://www.opengis.net/kml/2.2')))) {
    throw 'the KML schema did not load completely'
}

$files = [ordered]@{}
foreach ($f in $List.Split(';')) {
    $script:errs = New-Object System.Collections.ArrayList
    $s = New-Settings $false
    $s.ValidationType = [System.Xml.ValidationType]::Schema
    $s.Schemas = $set
    $s.ValidationFlags = $s.ValidationFlags -bor [System.Xml.Schema.XmlSchemaValidationFlags]::ReportValidationWarnings
    $s.add_ValidationEventHandler({ param($sender, $e) [void]$script:errs.Add("line $($e.Exception.LineNumber): $($e.Severity): $($e.Message)") })
    $r = [System.Xml.XmlReader]::Create($f, $s)
    try { while ($r.Read()) { } }
    catch [System.Xml.XmlException] { [void]$script:errs.Add("line $($_.Exception.LineNumber): not well-formed: $($_.Exception.Message)") }
    finally { $r.Close() }
    $files[(Split-Path $f -Leaf)] = @($script:errs | Select-Object -First 50)
}
$v = [System.Xml.XmlReader].Assembly.GetName()
@{ validator = ".NET $([System.Environment]::Version) $($v.Name) $($v.Version), OGC KML 2.2 (ogckml22.xsd)"; files = $files } | ConvertTo-Json -Depth 4 -Compress
