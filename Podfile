# Local candidate only. No pod install/build has been run on this host.
# Integrate with CocoaPods, then open Hamster.xcworkspace, NOT the xcodeproj.
# The containing app has no ML Kit dependency; registration does not load a model.
source 'https://cdn.cocoapods.org/'
platform :ios, '15.0'
project 'Hamster.xcodeproj'
use_frameworks! :linkage => :static

def minis_digital_ink
  pod 'MLKitDigitalInkRecognition', '= 2.0.0'
  pod 'MLKitCommon', '= 6.0.0'
  pod 'MLKitMDD', '= 4.0.0'
end

target 'Hamster' do
  target 'HamsterKeyboard' do
    minis_digital_ink
  end
  target 'SbxlmKeyboard' do
    minis_digital_ink
  end
end

post_install do |installer|
  # Never waive extension API safety to force a dependency to compile.
  installer.pods_project.targets.each do |target|
    target.build_configurations.each do |config|
      config.build_settings['APPLICATION_EXTENSION_API_ONLY'] = 'YES'
    end
  end
end
